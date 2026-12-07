"""Личный фикс пригласившему за первое пополнение реферала.

``User.referral_first_topup_bonus_kopeks``: NULL — общие правила, число — замена
общего фикса (0 отключает фикс лично этому партнёру). Процент комиссии от этого
не меняется.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import settings
from app.services import referral_reward_service as engine, referral_service
from app.services.referral_reward_service import (
    LevelConfig,
    ReferralRewardLevelService,
    RewardEvent,
    build_reward_components,
)
from app.utils.user_utils import (
    get_effective_referral_inviter_bonus_kopeks,
    get_personal_referral_first_topup_bonus_kopeks,
)


def _user(uid: int, *, referred_by: int | None = None, first_bonus: int | None = None):
    return SimpleNamespace(
        id=uid,
        telegram_id=1000 + uid,
        full_name=f'User {uid}',
        language='ru',
        referred_by_id=referred_by,
        has_made_first_topup=False,
        referral_commission_percent=None,
        referral_first_topup_bonus_kopeks=first_bonus,
        balance_kopeks=0,
    )


class TestHelpers:
    def test_personal_none_falls_back_to_global(self, monkeypatch):
        monkeypatch.setattr(settings, 'REFERRAL_INVITER_BONUS_KOPEKS', 7000, raising=False)
        user = _user(1)
        assert get_personal_referral_first_topup_bonus_kopeks(user) is None
        assert get_effective_referral_inviter_bonus_kopeks(user) == 7000

    def test_personal_value_wins_including_zero(self, monkeypatch):
        monkeypatch.setattr(settings, 'REFERRAL_INVITER_BONUS_KOPEKS', 7000, raising=False)
        assert get_effective_referral_inviter_bonus_kopeks(_user(1, first_bonus=30000)) == 30000
        assert get_effective_referral_inviter_bonus_kopeks(_user(1, first_bonus=0)) == 0

    def test_missing_attribute_or_user_is_default(self, monkeypatch):
        monkeypatch.setattr(settings, 'REFERRAL_INVITER_BONUS_KOPEKS', 7000, raising=False)
        assert get_effective_referral_inviter_bonus_kopeks(None) == 7000
        assert get_effective_referral_inviter_bonus_kopeks(SimpleNamespace(id=1)) == 7000


@pytest.fixture
def legacy(monkeypatch):
    referral = _user(2, referred_by=1)
    referrer = _user(1)
    users = {1: referrer, 2: referral}
    balance_credits: list[dict] = []
    earnings: list[dict] = []

    async def fake_get_user_by_id(_db, uid):
        return users.get(uid)

    async def fake_add_user_balance(_db, user, amount, description, **kwargs):
        balance_credits.append({'user_id': user.id, 'amount': amount})
        return True

    async def fake_create_referral_earning(**kwargs):
        earnings.append(kwargs)
        return SimpleNamespace(id=len(earnings))

    monkeypatch.setattr(referral_service, 'get_user_by_id', fake_get_user_by_id)
    monkeypatch.setattr(referral_service, 'add_user_balance', fake_add_user_balance)
    monkeypatch.setattr(referral_service, 'create_referral_earning', fake_create_referral_earning)
    monkeypatch.setattr(referral_service, 'get_user_campaign_id', AsyncMock(return_value=None))
    monkeypatch.setattr(referral_service, 'get_referral_reward_payment_count', AsyncMock(return_value=0))
    monkeypatch.setattr(referral_service, '_is_commission_limit_reached', AsyncMock(return_value=False))
    monkeypatch.setattr(referral_service, 'send_referral_notification', AsyncMock(return_value=True))

    monkeypatch.setattr(settings, 'REFERRAL_REWARD_SCHEME', 'legacy')
    monkeypatch.setattr(settings, 'REFERRAL_MINIMUM_TOPUP_KOPEKS', 10000, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_FIRST_TOPUP_BONUS_KOPEKS', 5000, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_INVITER_BONUS_KOPEKS', 7000, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_COMMISSION_PERCENT', 25, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_FIRST_PAYMENT_COMMISSION_PERCENT', None, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_RECURRING_COMMISSION_TIERS', '', raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_MAX_COMMISSION_PAYMENTS', 0, raising=False)

    return SimpleNamespace(referral=referral, referrer=referrer, balance_credits=balance_credits, earnings=earnings)


class TestLegacyScheme:
    async def test_personal_fixed_replaces_global_on_first_topup(self, legacy):
        legacy.referrer.referral_first_topup_bonus_kopeks = 30000

        await referral_service.process_referral_topup(AsyncMock(), 2, 20000)

        by_user = {c['user_id']: c['amount'] for c in legacy.balance_credits}
        assert by_user[legacy.referrer.id] == 30000 + 5000  # личный фикс + 25% от 20000
        assert by_user[legacy.referral.id] == 5000  # бонус приглашённому не меняется
        assert [e['amount_kopeks'] for e in legacy.earnings] == [35000]

    async def test_personal_zero_disables_fixed_but_keeps_commission(self, legacy):
        legacy.referrer.referral_first_topup_bonus_kopeks = 0

        await referral_service.process_referral_topup(AsyncMock(), 2, 20000)

        by_user = {c['user_id']: c['amount'] for c in legacy.balance_credits}
        assert by_user[legacy.referrer.id] == 5000

    async def test_without_personal_global_fixed_is_used(self, legacy):
        await referral_service.process_referral_topup(AsyncMock(), 2, 20000)

        by_user = {c['user_id']: c['amount'] for c in legacy.balance_credits}
        assert by_user[legacy.referrer.id] == 7000 + 5000

    async def test_repeat_topup_ignores_personal_fixed(self, legacy):
        legacy.referrer.referral_first_topup_bonus_kopeks = 30000
        legacy.referral.has_made_first_topup = True

        await referral_service.process_referral_topup(AsyncMock(), 2, 20000)

        assert [c['amount'] for c in legacy.balance_credits] == [5000]


def _level(level: int, **kwargs) -> LevelConfig:
    base = {
        'is_active': True,
        'reward_mode': 'money',
        'trigger': 'every_topup',
        'referrer_percent': None,
        'referrer_fixed_kopeks': None,
        'referrer_days': 0,
        'referrer_tariff_id': None,
        'referee_fixed_kopeks': None,
        'referee_days': 0,
        'referee_tariff_id': None,
        'max_payments': 0,
        'required_referrals': 0,
        'required_referrals_active_only': True,
    }
    base.update(kwargs)
    return LevelConfig(level=level, **base)


@pytest.fixture
def chain(monkeypatch):
    """Цепочка 3 → 2 → 1 и схема 'levels' в режиме цепочки."""
    users = {1: _user(1), 2: _user(2, referred_by=1), 3: _user(3, referred_by=2)}

    async def fake_get_user_by_id(_db, uid):
        return users.get(uid)

    async def no_prior_payments(_db, _referrer_id, _referral_id, _level, since=None):
        return 0

    monkeypatch.setattr(engine, 'get_user_by_id', fake_get_user_by_id)
    monkeypatch.setattr(engine, 'count_level_payments', no_prior_payments)
    monkeypatch.setattr(settings, 'REFERRAL_REWARD_SCHEME', 'levels')
    monkeypatch.setattr(settings, 'REFERRAL_LEVELS_MODE', 'chain', raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_MAX_LEVEL_DEPTH', 3)
    return users


def _install_levels(monkeypatch, configs: dict[int, LevelConfig]):
    async def fake_get_level(_db, level):
        return configs.get(level)

    monkeypatch.setattr(
        ReferralRewardLevelService, 'get_level', classmethod(lambda cls, db, level: fake_get_level(db, level))
    )


class TestLevelsScheme:
    @pytest.mark.asyncio
    async def test_personal_fixed_replaces_level_fixed_for_direct_on_first_topup(self, chain, monkeypatch):
        chain[2].referral_first_topup_bonus_kopeks = 300_00
        chain[1].referral_first_topup_bonus_kopeks = 300_00
        _install_levels(
            monkeypatch,
            {
                1: _level(1, referrer_percent=10, referrer_fixed_kopeks=50_00),
                2: _level(2, referrer_fixed_kopeks=20_00),
            },
        )
        components = await build_reward_components(
            None, chain[3], event=RewardEvent.FIRST_TOPUP, topup_amount_kopeks=1000_00
        )
        # Уровень 1 (прямой): 10% + личный фикс вместо 50 ₽. Уровень 2 — фикс уровня.
        assert [(c.recipient_id, c.money_kopeks) for c in components] == [(2, 100_00 + 300_00), (1, 20_00)]

    @pytest.mark.asyncio
    async def test_repeat_topup_uses_level_fixed(self, chain, monkeypatch):
        chain[2].referral_first_topup_bonus_kopeks = 300_00
        _install_levels(monkeypatch, {1: _level(1, referrer_percent=10, referrer_fixed_kopeks=50_00)})
        components = await build_reward_components(
            None, chain[3], event=RewardEvent.REPEAT_TOPUP, topup_amount_kopeks=1000_00
        )
        assert [c.money_kopeks for c in components] == [100_00 + 50_00]

    @pytest.mark.asyncio
    async def test_personal_zero_removes_level_fixed_on_first_topup(self, chain, monkeypatch):
        chain[2].referral_first_topup_bonus_kopeks = 0
        _install_levels(monkeypatch, {1: _level(1, referrer_percent=10, referrer_fixed_kopeks=50_00)})
        components = await build_reward_components(
            None, chain[3], event=RewardEvent.FIRST_TOPUP, topup_amount_kopeks=1000_00
        )
        assert [c.money_kopeks for c in components] == [100_00]
