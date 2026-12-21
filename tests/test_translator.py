from __future__ import annotations

import pytest

from app.core.classifier import Tag, is_user_action, tags_of
from app.core.translator import CATEGORIES, FALLBACK, PRIVATE_ONLY, UNTRANSLATED_CATEGORY, translate


def tr(line: str, device: str = "", path: str = "") -> str:
    return translate(line, tags_of(line), device, path).text


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("IVI SYS: Ignition ON", "Ignição ligada"),
        ("IVI SYS: Ignition OFF", "Ignição desligada"),
        ('TCU: Remote command "Door lock" received from app success', "Comando remoto recebido pelo veículo: Door lock (sucesso)"),
        ("TCU: Doors locked (remote)", "Portas travadas (por comando remoto)"),
        ("FlightPilot: Motors START", "Motores ligados"),
        ("FlightPilot: TAKEOFF lat=-21.78809 lon=-46.56131", "Decolagem do drone em -21.78809, -46.56131"),
        ("WearOS Workout Start type=Corrida", "Início de treino (Corrida)"),
        ("WearOS HeartRate 112 bpm", "Medição de batimentos cardíacos: 112 bpm"),
        ("Google Wallet NFC payment amount=23,50 terminal=X success", "Pagamento por aproximação (NFC), valor 23,50 (sucesso)"),
        ("I KeyguardViewMediator: KEYGUARD_HIDDEN", "Tela desbloqueada (tela de bloqueio ocultada)"),
        ("I Telecom: Incoming call from +55 11 90000-0001 state=RINGING", "Chamada recebida: +55 11 90000-0001"),
        ("I Telecom: Call disconnected cause=REMOTE duration=97s", "Chamada encerrada (duração registrada: 97s)"),
    ],
)
def test_specific_rules(line: str, expected: str) -> None:
    assert tr(line) == expected


def test_bluetooth_connection_with_target() -> None:
    text = tr('IVI BT: HFP connected device name="Galaxy de Teste" addr=3C:8D:20:4A:11:7E')
    assert text == 'Bluetooth: conectou ao dispositivo "Galaxy de Teste" (MAC 3C:8D:20:4A:11:7E)'


def test_wifi_disconnect_names_network() -> None:
    text = tr('I WifiClientModeImpl: disconnected from SSID="REDE_CASA" BSSID=a4:2b:b0:10:20:30 reason=3')
    assert text == 'Wi-Fi: desconectou de "REDE_CASA" (BSSID A4:2B:B0:10:20:30)'


def test_biometric_outcome_and_literal_code() -> None:
    text = tr("W FingerprintService: authenticate: fingerprint not matched, result=rejected package=com.whatsapp")
    assert "falha" in text and "WhatsApp" in text and "(código: rejected)" in text


def test_undocumented_codes_are_shown_literally() -> None:
    text = tr("I FingerprintService: onAcquired vendorCode=M fingerprint auth")
    assert "(código: M)" in text


def test_fallback_is_honest() -> None:
    result = translate("I Foo: bar baz qux", 0)
    assert result.generic and result.category == UNTRANSLATED_CATEGORY
    assert result.text.startswith(FALLBACK)


def test_private_only_message() -> None:
    result = translate("locationd[90] <Notice>: <private>", 0)
    assert result.text.startswith(PRIVATE_ONLY) or "<private>" in result.text


def test_categories_are_unique_and_include_fallback() -> None:
    assert len(CATEGORIES) == len(set(CATEGORIES))
    assert CATEGORIES[-1] == UNTRANSLATED_CATEGORY


def test_app_names_from_packages() -> None:
    assert "WhatsApp" in tr("START u0 {act=android.intent.action.MAIN cmp=com.whatsapp/.HomeActivity} from uid 10123")
    assert "Google Maps" in tr('time="2025-03-14 18:30:05" type=ACTIVITY_RESUMED package=com.google.android.apps.maps')


def test_tags_and_user_classification() -> None:
    tags = tags_of("BT HFP connected lat=-21.7 lon=-46.5")
    assert tags & Tag.REDE and tags & Tag.LOCALIZACAO
    assert is_user_action("I KeyguardViewMediator: KEYGUARD_HIDDEN")
    assert not is_user_action("D BatteryService: battery level=50%")
