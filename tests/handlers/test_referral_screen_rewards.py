"""Блок «Как работают награды» на экране реферальной программы (классическая схема)."""

import re
from types import SimpleNamespace

import pytest

from app.config import settings
from app.handlers.referral import _legacy_inviter_reward_lines
from app.localization.texts import get_texts


LANGUAGES = ['ru', 'en', 'ua', 'zh', 'fa']


def _user(*, percent: int | None = None, first_bonus: int | None = None):
    return SimpleNamespace(id=1, referral_commission_percent=percent, referral_first_topup_bonus_kopeks=first_bonus)


@pytest.fixture(autouse=True)
def _legacy_settings(monkeypatch):
    monkeypatch.setattr(settings, 'REFERRAL_INVITER_BONUS_KOPEKS', 10000, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_MINIMUM_TOPUP_KOPEKS', 20000, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_COMMISSION_PERCENT', 25, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_MAX_COMMISSION_PAYMENTS', 0, raising=False)


def test_shows_per_invite_reward_with_minimum_and_commission():
    texts = get_texts('ru')
    text = _legacy_inviter_reward_lines(_user(), texts)

    assert 'За каждого приглашённого вы получаете' in text
    assert texts.format_price(10000) in text
    assert texts.format_price(20000) in text
    assert '25%' in text


def test_personal_fixed_is_what_the_partner_sees():
    texts = get_texts('ru')
    text = _legacy_inviter_reward_lines(_user(first_bonus=35000), texts)

    assert texts.format_price(35000) in text
    assert texts.format_price(10000) not in text


def test_zero_commission_line_is_hidden():
    text = _legacy_inviter_reward_lines(_user(percent=0), get_texts('ru'))

    assert 'Комиссия' not in text
    assert '0%' not in text
    assert 'За каждого приглашённого' in text


def test_zero_global_commission_is_hidden_too(monkeypatch):
    monkeypatch.setattr(settings, 'REFERRAL_COMMISSION_PERCENT', 0, raising=False)
    monkeypatch.setattr(settings, 'REFERRAL_MAX_COMMISSION_PAYMENTS', 5, raising=False)

    assert 'Комиссия' not in _legacy_inviter_reward_lines(_user(), get_texts('ru'))


def test_zero_fixed_hides_per_invite_line():
    text = _legacy_inviter_reward_lines(_user(first_bonus=0), get_texts('ru'))

    assert 'За каждого приглашённого' not in text
    assert '25%' in text


def test_without_minimum_the_threshold_is_not_promised(monkeypatch):
    monkeypatch.setattr(settings, 'REFERRAL_MINIMUM_TOPUP_KOPEKS', 0, raising=False)

    text = _legacy_inviter_reward_lines(_user(), get_texts('ru'))

    assert 'после его первого пополнения' in text
    assert ' от <b>' not in text


@pytest.mark.parametrize('language', LANGUAGES)
@pytest.mark.parametrize('minimum', [0, 20000])
def test_lines_are_localized(language, minimum, monkeypatch):
    monkeypatch.setattr(settings, 'REFERRAL_MINIMUM_TOPUP_KOPEKS', minimum, raising=False)

    text = _legacy_inviter_reward_lines(_user(), get_texts(language))

    assert 'REFERRAL_' not in text
    assert text.count('\n•') == 2
    if language in {'en', 'zh', 'fa'}:
        assert re.search('[А-Яа-яЁё]', text) is None, text
