"""Serial protocol helpers shared by GUI and unit tests.

XIAO -> PC: newline-delimited JSON.
PC -> XIAO: uppercase text commands separated by one newline.
"""

from __future__ import annotations

import json


def decode_line(line: bytes | str) -> dict | None:
    """Return a validated JSON object or None for an incomplete/bad line."""
    if isinstance(line, bytes):
        try:
            line = line.decode("utf-8")
        except UnicodeDecodeError:
            return None
    try:
        value = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or not isinstance(value.get("type"), str):
        return None
    return value


def parse_id(value: str) -> int:
    """Students enter CAN IDs as HEX. 0x700..0x705 are reserved for control."""
    raw = value.strip()
    if not raw:
        raise ValueError("Podaj identyfikator CAN.")
    if raw.lower().startswith("0x"):
        raw = raw[2:]
    try:
        result = int(raw, 16)
    except ValueError as exc:
        raise ValueError("Identyfikator musi być szesnastkowy, np. 100 lub 0x100.") from exc
    if not 0 <= result < 0x700:
        raise ValueError("Dopuszczalny zakres dla ćwiczeń: 0x000–0x6FF.")
    return result


def parse_filter_id(value: str) -> int:
    """Receive monitor can filter even control IDs and 29-bit extended IDs."""
    raw = value.strip()
    if raw.lower().startswith("0x"):
        raw = raw[2:]
    try:
        result = int(raw, 16)
    except ValueError as exc:
        raise ValueError("Filtr musi mieć postać ID HEX.") from exc
    if not 0 <= result <= 0x1FFFFFFF:
        raise ValueError("ID poza zakresem 11/29-bit CAN.")
    return result


def parse_payload(value: str) -> bytes:
    """Accept bytes separated by whitespace, e.g. '01 AA FF'."""
    raw = value.strip()
    if not raw:
        return b""
    chunks = raw.replace(",", " ").split()
    if len(chunks) > 8:
        raise ValueError("Klasyczny CAN obsługuje maksymalnie 8 bajtów danych.")
    try:
        result = bytes(int(chunk, 16) for chunk in chunks)
    except ValueError as exc:
        raise ValueError("Dane wpisz jako bajty HEX, np. 01 AA FF.") from exc
    if any(len(chunk.removeprefix("0x")) > 2 for chunk in chunks):
        raise ValueError("Każdy bajt musi mieć maksymalnie dwie cyfry HEX.")
    return result


def make_send_command(can_id: int, payload: bytes) -> str:
    if not 0 <= can_id < 0x700 or len(payload) > 8:
        raise ValueError("Nieprawidłowa ramka CAN")
    suffix = "".join(f" {byte:02X}" for byte in payload)
    return f"SEND {can_id:03X}{suffix}"


def ready_mask_to_bools(mask: int) -> list[bool]:
    return [bool(mask & (1 << i)) for i in range(2)]


def can_start(mask: int, ids: list[int], mode: str, node: int) -> bool:
    return (
        mask == 0b11
        and len(ids) == 2
        and len(set(ids)) == 2
        and all(0 <= can_id < 0x700 for can_id in ids)
        and mode == "normal"
        and node == 1  # ECU1 coordinates; both nodes compete.
    )


def race_summary(results: dict[int, dict]) -> str:
    if set(results) != {1, 2}:
        return "Oczekiwanie na wyniki obu ECU…"
    rows = list(results.values())
    if not all(r.get("queued") and r.get("complete") and r.get("clean")
               and r.get("expected") == 24 and r.get("peer_rx") == 24
               and r.get("tx_failed_delta") == 0 for r in rows):
        return "Próba niepełna lub błędy CAN — sprawdź diagnostykę i powtórz."
    high, low = sorted(rows, key=lambda r: r["id"])
    if high.get("arb_lost_delta", 0) == 0 and low.get("arb_lost_delta", 0) > 0:
        return f"Arbitraż potwierdzony: ECU {high['node']} (0x{high['id']:03X}) ma wyższy priorytet."
    if any(r.get("arb_lost_delta", 0) for r in rows):
        return "Wykryto arbitraż, ale wynik nietypowy — sprawdź obcy ruch i powtórz."
    return "48 ramek wymienionych, ale brak utraty arbitrażu — powtórz próbę."
