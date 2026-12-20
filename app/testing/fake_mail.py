"""A fake mailbox with bank alerts built in the same layout as the real ones.

The emails go through the real parsers, sync and duplicate checks, so an end-to-end
test exercises the whole pipeline without touching Gmail or Outlook. The HTML follows
the masked fixtures in tests/fixtures/ (BCP debit purchase, Interbank card purchase,
Plin receipt). Every name, card and operation number here is made up.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from html import escape
from typing import Iterator

from app.banks import BCP_SENDER, INTERBANK_SENDER
from app.config import LIMA_TZ
from app.ingest.outlook_client import MailQuery
from app.parsers.base import RawEmail, fold

MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre",
          "octubre", "noviembre", "diciembre"]
MONTHS_SHORT = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Set", "Oct", "Nov", "Dic"]


def _amount(value: str) -> str:
    """'1234.5' -> '1,234.50' (Peruvian style: comma thousands, dot decimals)."""
    return f"{Decimal(value):,.2f}"


def _time12(when: datetime) -> str:
    hour = when.hour % 12 or 12
    return f"{hour:02d}:{when.minute:02d} {'PM' if when.hour >= 12 else 'AM'}"  # 08:16 PM


# --- builders: one per template ----------------------------------------------------


def bcp_debit_purchase(msg_id: str, when: datetime, amount: str, merchant: str, last4: str, operation: str,
                       first_name: str = "Cliente") -> RawEmail:
    """BCP debit card purchase (section 4.1). A merchant 'PLIN-<NAME>' is a Plin payment (4.4)."""
    money = f"S/ {_amount(amount)}"
    date_s = f"{when.day:02d} de {MONTHS[when.month - 1]} de {when.year} - {_time12(when)}"
    html = f"""<html><body>
<table width="600">
  <tr><td><p>Hola {escape(first_name)},</p></td></tr>
  <tr><td><p>Realizaste un consumo de <b>{money}</b> con tu Tarjeta de D&eacute;bito BCP en <b>{escape(merchant)}</b>.</p></td></tr>
  <tr><td><p>Por tu seguridad, te enviamos los datos de tu operaci&oacute;n.</p></td></tr>
</table>
<table width="600">
  <tr><td colspan="2"><h3>Monto</h3></td></tr>
  <tr><td>Total del consumo</td><td align="right"><b>{money}</b></td></tr>
</table>
<table width="600">
  <tr><td colspan="2"><h3>Datos de la operaci&oacute;n</h3></td></tr>
  <tr><td>Operaci&oacute;n realizada</td><td align="right">Consumo Tarjeta de D&eacute;bito</td></tr>
  <tr><td>Fecha y hora</td><td align="right">{date_s}</td></tr>
  <tr><td>N&uacute;mero de Tarjeta de D&eacute;bito</td><td align="right">************{last4}</td></tr>
  <tr><td>Empresa</td><td align="right">{escape(merchant)}</td></tr>
  <tr><td>N&uacute;mero de operaci&oacute;n</td><td align="right">{operation}</td></tr>
</table>
</body></html>"""
    return RawEmail(message_id=msg_id, sender=f"BCP Notificaciones <{BCP_SENDER}>",
                    subject="Realizaste un consumo con tu Tarjeta de Débito BCP",
                    received_at=when + timedelta(minutes=1), html=html)


def bcp_unreadable(msg_id: str, when: datetime, first_name: str = "Cliente") -> RawEmail:
    """A BCP alert whose layout changed: the parser recognizes it but can't find the amount."""
    html = f"""<html><body>
<p>Hola {escape(first_name)},</p>
<p>Realizaste un consumo con tu Tarjeta de D&eacute;bito BCP.</p>
<p>Revisa el detalle en tu app.</p>
</body></html>"""
    return RawEmail(message_id=msg_id, sender=f"BCP Notificaciones <{BCP_SENDER}>",
                    subject="Realizaste un consumo con tu Tarjeta de Débito BCP",
                    received_at=when, html=html)


def interbank_card_purchase(msg_id: str, when: datetime, amount: str, merchant: str, last4: str,
                            currency: str = "PEN", product: str = "Visa Clásica",
                            first_name: str = "Cliente") -> RawEmail:
    """Interbank card purchase (section 4.3). No operation number; 'S/.' or '$'."""
    money = f"S/. {_amount(amount)}" if currency == "PEN" else f"$ {_amount(amount)}"
    html = f"""<!DOCTYPE html><html><head><meta charset="UTF-8"/></head><body>
<table width="100%"><tr><td>
  <div><span>{escape(first_name)}, realizaste un consumo con tu Tarjeta Interbank {escape(product)}</span></div>
  <div>Conoce el detalle:</div>
  <div>
    Tarjeta: <span style="font-weight: bold;">****{last4}</span><br>Comercio:
    <span style="font-weight: bold;">{escape(merchant)}</span><br>Monto:
    <span style="font-weight: bold;">{money}</span><br>Fecha:
    <span style="font-weight: bold;">{when.strftime('%d/%m/%Y')}</span><br>Hora:
    <span style="font-weight: bold;">{_time12(when)}</span><br>
  </div>
</td></tr></table>
</body></html>"""
    return RawEmail(message_id=msg_id, sender=f"Interbank <{INTERBANK_SENDER}>",
                    subject=f"{first_name}, realizaste un consumo con tu Tarjeta Interbank",
                    received_at=when + timedelta(minutes=1), html=html)


def plin_payment(msg_id: str, when: datetime, amount: str, recipient: str, last4: str, operation: str,
                 destination: str = "Plin") -> RawEmail:
    """Interbank 'Constancia de Pago Plin' (section 4.2)."""
    date_s = f"{when.day:02d} {MONTHS_SHORT[when.month - 1]} {when.year} {_time12(when)}"
    html = f"""<html><body><div class="container">
  <h1>Constancia de Pago Plin</h1>
  <p>Te enviamos el detalle de tu operaci&oacute;n</p>
  <div class="row"><div class="label">C&oacute;digo de operaci&oacute;n</div><div class="value">{operation}</div></div>
  <div class="row"><div class="label">Fecha y hora</div><div class="value">{date_s}</div></div>
  <div class="row"><div class="label">Cuenta cargo</div><div class="value">Cuenta Simple Soles ***{last4}</div></div>
  <div class="row"><div class="label">Destinatario</div><div class="value">{escape(recipient)}</div></div>
  <div class="row"><div class="label">Destino</div><div class="value">{escape(destination)}</div></div>
  <div class="row"><div class="label">Monto y moneda</div><div class="value">S/ {_amount(amount)}</div></div>
</div></body></html>"""
    return RawEmail(message_id=msg_id, sender=f"Interbank <{INTERBANK_SENDER}>",
                    subject="Constancia de Pago Plin", received_at=when + timedelta(minutes=1), html=html)


# --- the mailbox -----------------------------------------------------------------

_GMAIL_QUERY = re.compile(r'from:(?P<sender>\S+)\s+subject:"(?P<subject>[^"]*)"(?:\s+after:(?P<after>\d+))?')


@dataclass
class FakeMailbox:
    """Answers the same queries the app sends to Gmail (a search string) or Outlook (MailQuery)."""

    emails: list[RawEmail]

    def search(self, query) -> Iterator[str]:
        if isinstance(query, MailQuery):
            sender, subject, since = query.sender, query.subject, query.since
        else:
            m = _GMAIL_QUERY.fullmatch(str(query).strip())
            if not m:
                raise ValueError("the fake mailbox doesn't understand this query")
            sender, subject = m["sender"], m["subject"]
            since = datetime.fromtimestamp(int(m["after"]), tz=LIMA_TZ) if m["after"] else None
        hits = [
            e for e in self.emails
            if sender.lower() in e.sender.lower()
            and fold(subject) in fold(e.subject)
            and (since is None or (e.received_at and e.received_at >= since))
        ]
        hits.sort(key=lambda e: e.received_at, reverse=True)  # newest first, like Gmail
        for e in hits:
            yield e.message_id

    def get(self, message_id: str) -> RawEmail:
        for e in self.emails:
            if e.message_id == message_id:
                # A fresh copy: RawEmail caches its parsed lines.
                return RawEmail(message_id=e.message_id, sender=e.sender, subject=e.subject,
                                received_at=e.received_at, html=e.html, text=e.text)
        raise KeyError(message_id)
