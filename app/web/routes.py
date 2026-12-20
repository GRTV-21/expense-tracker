"""Web pages: sign-in, dashboard, Gmail accounts, onboarding, transactions, review.

Every page needs a signed-in user (`current_user`) and only shows that user's data.
Routes that call Gmail are plain `def` so FastAPI runs them in a worker thread.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, delete, select

from app.auth.google import (
    ConfigError,
    NotVerified,
    ReauthNeeded,
    ScopeNotGranted,
    decrypt_credentials,
    encrypt_credentials,
    finish_login,
    finish_web_sign_in,
    start_login,
    start_web_sign_in,
)
from app import fx, refunds, users
from app.banks import BANKS, TEMPLATES, templates_for_banks
from app.budget.forecast import period_containing
from app.budget.service import build_budget_view, clear_budgets, remove_limit, save_budgets
from app.categorize import categories_for, category_id_by_name, set_category, user_rule_for
from app.config import LIMA_TZ, get_settings
from app.db import get_engine, get_session, utcnow
from app.ingest.runner import runner
from app.auth import microsoft
from app.ingest.sync import OVERLAP, mail_query, open_mailbox
from app.models import (
    DEFAULT_USER_ID,
    Category,
    EmailAccount,
    EmailMessage,
    TrackingRule,
    Transaction,
    User,
    to_cents,
)
from app.normalize.money import MoneyParseError, format_money, parse_money
from app.normalize.quick_entry import QuickEntry, parse_quick_entry
from app.parsers.registry import parse_email
from app.reports import (
    NOT_SPENDING_TYPES,
    Totals,
    build_dashboard,
    count_needs_review,
    counts_as_spending,
    group_by_day,
    lima_start,
    lima_today,
    month_start,
    next_month,
)
from app.web import strings
from app.web.auth import LoginRequired, callback_url, current_user, is_allowed, maybe_user, sign_in, user_for_email
from app.web.strings import T

log = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals.update(t=T)
# "/static/style.css?v=<when the file last changed>": a browser or phone app never keeps an old copy
# of the styles after an update (a hand-bumped number was easy to forget).
templates.env.globals.update(
    static_v=lambda name: int((Path(__file__).parent / "static" / name).stat().st_mtime))
templates.env.filters.update(
    money=lambda amount, currency="PEN": format_money(amount, currency),
    dt=strings.fmt_datetime,
    day=strings.fmt_day,
    cat=strings.category_name,
    cat_icon=lambda name: strings.CATEGORY_ICONS.get(name, "•"),
    type_name=strings.type_name,
    time12=strings.fmt_time,
    when=lambda dt: strings.fmt_when(dt, lima_today()),
    long_date=lambda dt: strings.fmt_long(dt, lima_today()),
    day_title=lambda d: strings.fmt_day_title(d, lima_today()),
    header_date=strings.fmt_header_date,
    initial=strings.initial,
    soles0=strings.soles0,
    day_long=strings.fmt_day_long,
)
PAY_METHODS = T["pay_methods"]

SAMPLE_DAYS = 90
STATIC_DIR = Path(__file__).parent / "static"


# --- helpers -------------------------------------------------------------------


def flash(request: Request, message: str, kind: str = "ok") -> None:
    request.session.setdefault("flash", []).append([kind, message])


def render(request: Request, name: str, **context) -> HTMLResponse:
    me = getattr(request.state, "user", None)
    context.setdefault("flashes", request.session.pop("flash", []))
    context.setdefault("sync", runner.state)
    context.setdefault("me", me)
    context.setdefault("today", lima_today())
    if me is not None and "sync_label" not in context:
        context["sync_label"] = strings.fmt_ago(_last_sync(me.id), datetime.now(LIMA_TZ))
    return templates.TemplateResponse(request, name, context)


def _last_sync(user_id: int) -> datetime | None:
    with Session(get_engine()) as session:
        times = session.exec(
            select(EmailAccount.last_synced_at).where(EmailAccount.user_id == user_id, EmailAccount.status == "active")
        ).all()
    times = [t for t in times if t]
    return max(times) if times else None


def back(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def get_account(session: Session, account_id: int, user: User) -> EmailAccount:
    account = session.get(EmailAccount, account_id)
    if account is None or account.user_id != user.id:
        raise HTTPException(404)
    return account


def get_transaction(session: Session, tx_id: int, user: User) -> Transaction:
    tx = session.get(Transaction, tx_id)
    if tx is None or tx.user_id != user.id:
        raise HTTPException(404)
    return tx


def check_category(session: Session, category_id: int, user: User) -> Category:
    category = session.get(Category, category_id)
    if category is None or category.user_id not in (None, user.id):
        raise HTTPException(400)
    return category


def mask_long_numbers(line: str) -> str:
    """Show at most the last 4 digits of any long number (card/account numbers)."""
    return re.sub(r"\d{9,}", lambda m: "*" * (len(m.group()) - 4) + m.group()[-4:], line)


# --- app sign-in (no login needed for these) ----------------------------------------


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, user: User | None = Depends(maybe_user)):
    if user:
        return back("/")
    return render(request, "login.html")


@router.get("/login/start")
def login_start(request: Request):
    settings = get_settings()
    redirect_uri = callback_url(request, settings)
    try:
        url, state, verifier = start_login(settings, redirect_uri)
    except ConfigError as exc:
        flash(request, T["setup_missing"].format(error=exc), "error")
        return back("/login")
    request.session["oauth"] = {"purpose": "login", "state": state, "verifier": verifier, "redirect_uri": redirect_uri}
    return RedirectResponse(url, status_code=302)


def _finish_login(request: Request, session: Session, code: str, pending: dict):
    settings = get_settings()
    try:
        email, first_name = finish_login(settings, code, pending["state"], pending["verifier"], pending["redirect_uri"])
    except NotVerified:
        flash(request, T["login_not_verified"], "error")
        return back("/login")
    except Exception as exc:
        log.exception("app sign-in failed")
        flash(request, T["sign_in_error"].format(error=type(exc).__name__), "error")
        return back("/login")
    return _complete_login(request, session, email, first_name)


def _complete_login(request: Request, session: Session, email: str, first_name: str):
    """Google or Microsoft confirmed this email: let the person in if they're invited."""
    settings = get_settings()
    if not settings.allowed_emails:
        flash(request, T["login_no_invites"], "error")
        return back("/login")
    if not is_allowed(settings, email):
        log.info("sign-in refused for an email that is not invited")
        flash(request, T["login_not_invited"].format(email=email), "error")
        return back("/login")
    user = user_for_email(session, settings, email)
    if first_name and user.display_name != first_name:
        user.display_name = first_name[:60]
        session.add(user)
        session.commit()
    sign_in(request, user)
    return back("/")


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return back("/login")


@router.get("/sw.js", include_in_schema=False)
def service_worker():
    # Served from the root so it can control every page of the app.
    return FileResponse(STATIC_DIR / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


# --- dashboard and sync -----------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    accounts = session.exec(select(EmailAccount).where(EmailAccount.user_id == user.id)).all()
    if not accounts:
        return back("/accounts")
    data = build_dashboard(session, user.id)
    top = data.by_category[:4]
    rest = data.by_category[4:]
    biggest = max([tot.pen for _, tot in data.by_category] + [sum((tot.pen for _, tot in rest), Decimal("0"))]) or 1
    cats_top = [(name, tot, float(tot.pen / biggest * 100)) for name, tot in top]
    cats_rest = None
    if rest:
        rest_total = sum((tot.pen for _, tot in rest), Decimal("0"))
        cats_rest = {"n": len(rest), "total": rest_total, "width": float(rest_total / biggest * 100)}
    return render(
        request, "dashboard.html", d=data, accounts=accounts, cats_top=cats_top, cats_rest=cats_rest,
        budget=build_budget_view(session, user.id), badges=T["budget_badges"],
        month_name=strings.fmt_month(lima_today()).split()[0], first_name=user.display_name,
        notes=refunds.link_notes(session, data.recent),
    )


@router.post("/sync")
def sync_now(request: Request, user: User = Depends(current_user)):
    flash(request, T["sync_started"] if runner.start() else T["sync_already_running"])
    return back(request.headers.get("referer") or "/")


# --- Gmail accounts and Google sign-in -------------------------------------------


@router.get("/accounts", response_class=HTMLResponse)
def accounts_page(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    accounts = session.exec(select(EmailAccount).where(EmailAccount.user_id == user.id)).all()
    rules = session.exec(select(TrackingRule).where(TrackingRule.user_id == user.id, TrackingRule.enabled)).all()
    tracked: dict[int, list[str]] = {}
    for r in rules:
        tracked.setdefault(r.email_account_id, []).append(TEMPLATES[r.template_id].label if r.template_id in TEMPLATES else r.source)
    return render(request, "accounts.html", accounts=accounts, tracked=tracked,
                  needs_review=count_needs_review(session, user.id))


# --- budget -----------------------------------------------------------------------


def _parse_soles(text: str) -> Decimal:
    """'2,500.00' -> Decimal; raises MoneyParseError / ValueError when it isn't a positive amount in cents."""
    money = parse_money(f"S/ {text.strip()}")
    if money.amount <= 0:
        raise MoneyParseError("not positive")
    to_cents(money.amount)  # more than 2 decimals -> ValueError
    return money.amount


def _render_budget_settings(request: Request, session: Session, user: User, values: dict | None = None,
                            errors: dict[str, str] | None = None) -> HTMLResponse:
    """The settings form; after a failed save, with what was typed and what's wrong."""
    values, errors = values or {}, errors or {}
    view = build_budget_view(session, user.id)
    limited = {line.category.id for line in view.lines} if view else set()
    choices = sorted(
        (c for c in categories_for(session, user.id) if c.is_spending and c.id not in limited),
        key=lambda c: strings.category_name(c.name),
    )
    start_day = int(values.get("start_day", view.start_day if view else 1))
    response = render(
        request, "budget_settings.html", view=view, values=values, errors=errors, choices=choices,
        start_day=start_day, period=period_containing(lima_today(), start_day),
        limits_view=values.get("limits_view", user.budget_limits_view or "panel"),
        total_value=values.get("total", f"{view.total_limit:.2f}" if view and view.total_limit else ""),
    )
    if errors:
        response.status_code = 400
    return response


@router.get("/budget", response_class=HTMLResponse)
def budget_page(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """The month's budget in detail. Setting it up lives on /budget/settings."""
    view = build_budget_view(session, user.id)
    return render(request, "budget.html", view=view, badges=T["budget_badges"],
                  limits_view=user.budget_limits_view or "panel")


@router.get("/budget/settings", response_class=HTMLResponse)
def budget_settings_page(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    return _render_budget_settings(request, session, user)


@router.post("/budget/limits/{category_id}/remove")
def remove_budget_limit(
    request: Request, category_id: int, next: str = Form(""), user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """`next=budget` (the X on Presupuesto) returns there; the "Quitar" in Configurar stays in Configurar."""
    removed = remove_limit(session, user.id, category_id)
    if next == "budget":
        if removed:
            flash(request, T["budget_limit_removed_here"])
        return back("/budget")
    if removed:
        flash(request, T["budget_limit_removed"])
    return back("/budget/settings")


@router.post("/budget/remove")
def remove_budget(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    clear_budgets(session, user.id)
    flash(request, T["budget_removed"])
    return back("/budget")


@router.post("/budget/settings")
async def save_budget(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    form = await request.form()
    values = {k: str(v).strip() for k, v in form.items()}
    errors: dict[str, str] = {}
    try:
        start_day = min(max(int(values.get("start_day", 1)), 1), 31)
    except ValueError:
        start_day = 1
    values["start_day"] = str(start_day)

    total = None
    if values.get("total"):
        try:
            total = _parse_soles(values["total"])
        except (MoneyParseError, ValueError):
            errors["total"] = T["budget_amount_bad"]

    spending = {c.id for c in categories_for(session, user.id) if c.is_spending}
    limits: dict[int, Decimal] = {}
    for key, text in values.items():
        if not key.startswith("limit_") or not key[6:].isdigit() or int(key[6:]) not in spending or not text:
            continue  # an emptied box also removes that limit
        try:
            limits[int(key[6:])] = _parse_soles(text)
        except (MoneyParseError, ValueError):
            errors[key] = T["budget_limit_bad"]

    new_category, new_limit = values.get("new_category", ""), values.get("new_limit", "")
    if new_category or new_limit:
        if not new_category.isdigit() or int(new_category) not in spending:
            errors["new_category"] = T["budget_new_need_category"]
        elif not new_limit:
            errors["new_limit"] = T["budget_new_need_limit"]
        else:
            try:
                limits[int(new_category)] = _parse_soles(new_limit)
            except (MoneyParseError, ValueError):
                errors["new_limit"] = T["budget_limit_bad"]

    if errors:
        return _render_budget_settings(request, session, user, values, errors)
    save_budgets(session, user.id, total, start_day, limits)
    user.budget_limits_view = "list" if values.get("limits_view") == "list" else "panel"
    session.add(user)
    session.commit()
    flash(request, T["budget_saved"])
    return back("/budget")


@router.post("/settings/own-names")
def save_own_names(
    request: Request, own_names: str = Form(""), user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    names = [n.strip() for n in own_names.split(",") if n.strip()]
    user.own_names = ", ".join(names)[:300]
    session.add(user)
    session.commit()
    flash(request, T["own_names_saved"])
    return back("/accounts")


DELETE_WORD = "ELIMINAR"


@router.get("/settings/export.csv")
def export_movements(user: User = Depends(current_user), session: Session = Depends(get_session)):
    filename = f"mis-gastos-{lima_today():%Y-%m-%d}.csv"
    return Response(
        users.export_csv(session, user.id), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


def _delete_page(request: Request, session: Session, user: User, error: str = "") -> HTMLResponse:
    response = render(request, "delete.html", data=users.user_data(session, user.id), word=DELETE_WORD,
                      is_owner=user.id == DEFAULT_USER_ID, error=error)
    if error:
        response.status_code = 400
    return response


@router.get("/settings/delete", response_class=HTMLResponse)
def delete_account_page(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    return _delete_page(request, session, user)


@router.post("/settings/delete")
def delete_account(
    request: Request, confirm: str = Form(""), user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    if confirm.strip().upper() != DELETE_WORD:
        return _delete_page(request, session, user, T["delete_wrong_word"].format(word=DELETE_WORD))
    with runner.paused() as ok:
        if not ok:  # a sync is writing right now; deleting under it could leave rows behind
            flash(request, T["delete_busy"], "error")
            return back("/settings/delete")
        for account in session.exec(select(EmailAccount).where(EmailAccount.user_id == user.id)).all():
            if account.encrypted_token and account.provider != "outlook":
                _revoke(account.encrypted_token)
        user_id = user.id
        n = users.delete_user(session, user)
    log.info("user %s deleted their account (%d movements)", user_id, n)
    request.session.clear()
    flash(request, T["delete_done"])
    return back("/login")


@router.get("/auth/google/start")
def google_start(request: Request, hint: str | None = None, user: User = Depends(current_user)):
    settings = get_settings()
    redirect_uri = callback_url(request, settings)
    try:
        url, state, verifier = start_web_sign_in(settings, login_hint=hint or user.email, redirect_uri=redirect_uri)
    except ConfigError as exc:
        flash(request, T["setup_missing"].format(error=exc), "error")
        return back("/accounts")
    request.session["oauth"] = {"purpose": "gmail", "state": state, "verifier": verifier, "redirect_uri": redirect_uri}
    return RedirectResponse(url, status_code=302)


@router.get("/auth/google/callback")
def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    user: User | None = Depends(maybe_user),
    session: Session = Depends(get_session),
):
    """One callback URL for both app sign-in and connecting a Gmail account."""
    pending = request.session.pop("oauth", None) or {}
    is_login = pending.get("purpose") == "login"
    fail_to = "/login" if is_login else "/accounts"
    if error or not code:
        flash(request, T["sign_in_error"].format(error=error or "sin código"), "error")
        return back(fail_to)
    if not state or pending.get("state") != state:
        flash(request, T["sign_in_error"].format(error="la sesión de inicio no coincide; intenta de nuevo"), "error")
        return back(fail_to)
    if is_login:
        return _finish_login(request, session, code, pending)

    if user is None:  # connecting Gmail needs a signed-in user
        raise LoginRequired()
    settings = get_settings()
    try:
        creds = finish_web_sign_in(settings, code, state, pending["verifier"], pending["redirect_uri"])
        from app.ingest.gmail_client import GmailClient

        address = GmailClient(creds).account_email().lower()
    except ScopeNotGranted:
        flash(request, T["scope_not_granted"], "error")
        return back("/accounts")
    except Exception as exc:  # show a short message; never the token
        log.exception("Google sign-in failed")
        flash(request, T["sign_in_error"].format(error=type(exc).__name__), "error")
        return back("/accounts")
    return _account_connected(request, session, user, address, "gmail", encrypt_credentials(settings, creds))


def _account_connected(
    request: Request, session: Session, user: User, address: str, provider: str, encrypted_token: str
):
    """Save the mailbox's encrypted access, then onboarding (first time) or a sync."""
    account = session.exec(
        select(EmailAccount).where(EmailAccount.user_id == user.id, EmailAccount.email == address)
    ).first()
    if account is not None and account.provider != provider:  # e.g. a Microsoft account named like a Gmail
        flash(request, T["account_other_provider"].format(
            email=address, provider=T["provider_names"].get(account.provider, account.provider)), "error")
        return back("/accounts")
    account = account or EmailAccount(user_id=user.id, email=address, provider=provider)
    account.encrypted_token = encrypted_token
    account.status = "active"
    account.last_error = None
    session.add(account)
    session.commit()
    flash(request, T["connected_ok"].format(email=address))

    has_rules = session.exec(select(TrackingRule.id).where(TrackingRule.email_account_id == account.id)).first()
    if has_rules:
        runner.start()
        return back("/accounts")
    return back(f"/accounts/{account.id}/onboarding")


# --- Microsoft: sign-in and Outlook / Hotmail mailboxes ---------------------------


def _ms_error(exc: Exception) -> str:
    """A short, safe name for what went wrong (Microsoft's error code, never a token)."""
    return str(exc) if isinstance(exc, microsoft.MicrosoftError) else type(exc).__name__


def _ms_start(request: Request, purpose: str, fail_to: str, login_hint: str | None = None):
    settings = get_settings()
    redirect_uri = callback_url(request, settings, microsoft.CALLBACK_PATH)
    try:
        if purpose == "login":
            url, flow = microsoft.start_login(settings, redirect_uri)
        else:
            url, flow = microsoft.start_connect(settings, redirect_uri, login_hint)
    except ConfigError as exc:
        flash(request, T["setup_missing"].format(error=exc), "error")
        return back(fail_to)
    except Exception as exc:  # Microsoft unreachable
        log.exception("couldn't start the Microsoft sign-in")
        flash(request, T["ms_sign_in_error"].format(error=type(exc).__name__), "error")
        return back(fail_to)
    request.session["oauth"] = {"purpose": purpose, "provider": "microsoft", "flow": flow}
    return RedirectResponse(url, status_code=302)


@router.get("/login/microsoft")
def login_microsoft(request: Request):
    return _ms_start(request, "login", "/login")


@router.get("/auth/microsoft/start")
def microsoft_start(request: Request, hint: str | None = None, user: User = Depends(current_user)):
    return _ms_start(request, "mail", "/accounts", login_hint=hint)


@router.get("/auth/microsoft/callback")
def microsoft_callback(
    request: Request, user: User | None = Depends(maybe_user), session: Session = Depends(get_session)
):
    """One callback URL for both app sign-in and connecting an Outlook mailbox."""
    pending = request.session.pop("oauth", None) or {}
    flow = pending.get("flow") if pending.get("provider") == "microsoft" else None
    is_login = pending.get("purpose") == "login"
    fail_to = "/login" if is_login else "/accounts"
    params = dict(request.query_params)
    if params.get("error") or not params.get("code"):
        # Only the short error code: error_description can be long and carries trace ids.
        flash(request, T["ms_sign_in_error"].format(error=params.get("error") or "sin código"), "error")
        return back(fail_to)
    if not flow or params.get("state") != flow.get("state"):
        flash(request, T["ms_sign_in_error"].format(error="la sesión de inicio no coincide; intenta de nuevo"), "error")
        return back(fail_to)
    settings = get_settings()

    if is_login:
        try:
            who = microsoft.finish_login(settings, flow, params)
        except NotVerified:
            flash(request, T["login_ms_personal_only"], "error")
            return back("/login")
        except Exception as exc:
            log.exception("Microsoft app sign-in failed")
            flash(request, T["ms_sign_in_error"].format(error=_ms_error(exc)), "error")
            return back("/login")
        return _complete_login(request, session, who.email, who.first_name)

    if user is None:  # connecting a mailbox needs a signed-in user
        raise LoginRequired()
    try:
        address, encrypted, token = microsoft.finish_connect(settings, flow, params)
        from app.ingest.outlook_client import OutlookClient

        if not OutlookClient(token).has_mailbox():
            flash(request, T["ms_no_mailbox"].format(email=address), "error")
            return back("/accounts")
    except ScopeNotGranted:
        flash(request, T["ms_scope_not_granted"], "error")
        return back("/accounts")
    except NotVerified:
        flash(request, T["login_ms_personal_only"], "error")
        return back("/accounts")
    except Exception as exc:  # show a short message; never the token
        log.exception("Microsoft mailbox connection failed")
        flash(request, T["ms_sign_in_error"].format(error=_ms_error(exc)), "error")
        return back("/accounts")
    return _account_connected(request, session, user, address, "outlook", encrypted)


def reconnect_url(account: EmailAccount) -> str:
    provider = "microsoft" if account.provider == "outlook" else "google"
    return f"/auth/{provider}/start?" + urlencode({"hint": account.email})


MICROSOFT_DOMAINS = ("hotmail.", "outlook.", "live.", "msn.")


def is_microsoft_email(email: str | None) -> bool:
    """hotmail.com, outlook.es, live.com.pe, msn.com... (used only to order the connect buttons)."""
    return bool(email) and email.rsplit("@", 1)[-1].lower().startswith(MICROSOFT_DOMAINS)


templates.env.globals.update(reconnect_url=reconnect_url, is_microsoft_email=is_microsoft_email)


@router.post("/accounts/{account_id}/disconnect")
def disconnect(
    request: Request, account_id: int, delete_data: bool = Form(False), user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    account = get_account(session, account_id, user)
    if account.encrypted_token and account.provider != "outlook":
        _revoke(account.encrypted_token)
    if delete_data:
        message_ids = select(EmailMessage.id).where(EmailMessage.email_account_id == account.id)
        session.exec(delete(Transaction).where(Transaction.email_message_id.in_(message_ids)))
        session.exec(delete(EmailMessage).where(EmailMessage.email_account_id == account.id))
        session.exec(delete(TrackingRule).where(TrackingRule.email_account_id == account.id))
        session.delete(account)
    else:
        account.encrypted_token = None
        account.status = "disconnected"
        session.add(account)
    session.commit()
    # Microsoft has no revoke call for personal accounts: the person removes the app's permission themselves.
    flash(request, T["disconnected_ok_ms"] if account.provider == "outlook" else T["disconnected_ok"])
    return back("/accounts")


RESCAN_DAYS = (7, 30, 90)  # "Volver a buscar": how far back, as in onboarding's history


@router.post("/accounts/{account_id}/rescan")
def rescan(
    request: Request, account_id: int, days: int = Form(30), user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    """Look through the last N days of this mailbox again (e.g. after an outage).

    The next sync starts from N days ago instead of from the last sync. Emails already
    read are skipped without downloading them, and the duplicate check keeps anything
    already saved from being saved twice, so it's safe to press any time.
    """
    account = get_account(session, account_id, user)
    if days not in RESCAN_DAYS:
        raise HTTPException(400)
    if account.status != "active":
        flash(request, T["rescan_needs_reauth"], "error")
        return back("/accounts")
    rules = session.exec(
        select(TrackingRule).where(TrackingRule.email_account_id == account.id, TrackingRule.enabled)
    ).all()
    if not rules:
        flash(request, T["rescan_no_banks"], "error")
        return back(f"/accounts/{account.id}/onboarding")
    # A sync running now would write "synced until now" over the rewind when it finishes.
    with runner.paused() as free:
        if not free:
            flash(request, T["rescan_busy"], "error")
            return back("/accounts")
        start_from = utcnow() - timedelta(days=days) + OVERLAP  # the sync goes back OVERLAP more
        for rule in rules:
            if rule.last_synced_at is None or rule.last_synced_at > start_from:
                rule.last_synced_at = start_from
                session.add(rule)
        session.commit()
    runner.start()
    flash(request, T["rescan_started"].format(email=account.email, days=days))
    return back("/accounts")


def _revoke(encrypted_token: str) -> None:
    """Best effort: also tell Google to drop the access."""
    try:
        creds = decrypt_credentials(get_settings(), encrypted_token)
        token = creds.refresh_token or creds.token
        if token:
            requests.post("https://oauth2.googleapis.com/revoke", params={"token": token}, timeout=10)
    except Exception:
        log.warning("couldn't revoke the Google token (it is deleted here anyway)")


# --- onboarding: choose banks, confirm a real sample ----------------------------


@router.get("/accounts/{account_id}/onboarding", response_class=HTMLResponse)
def onboarding(
    request: Request, account_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    account = get_account(session, account_id, user)
    rules = session.exec(select(TrackingRule).where(TrackingRule.email_account_id == account.id, TrackingRule.enabled)).all()
    chosen = {TEMPLATES[r.template_id].bank for r in rules if r.template_id in TEMPLATES}
    return render(request, "onboarding.html", account=account, banks=BANKS, chosen=chosen)


@router.post("/accounts/{account_id}/onboarding")
def onboarding_submit(
    account_id: int, banks: list[str] = Form(default=[]), scan_all: bool = Form(False),
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    get_account(session, account_id, user)
    selected = BANKS if scan_all or not banks else banks
    return back(f"/accounts/{account_id}/onboarding/samples?" + urlencode([("bank", b) for b in selected]))


@router.get("/accounts/{account_id}/onboarding/samples", response_class=HTMLResponse)
def onboarding_samples(
    request: Request, account_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    account = get_account(session, account_id, user)
    banks = request.query_params.getlist("bank") or BANKS
    settings = get_settings()
    try:
        mail = open_mailbox(settings, session, account)
    except ReauthNeeded:
        account.status = "needs_reauth"
        session.add(account)
        session.commit()
        flash(request, T["status_needs_reauth"], "error")
        return back("/accounts")

    tracked = set(session.exec(
        select(TrackingRule.template_id).where(TrackingRule.email_account_id == account.id, TrackingRule.enabled)
    ).all())
    samples = []
    since = datetime.now(LIMA_TZ) - timedelta(days=SAMPLE_DAYS)
    for template in templates_for_banks(banks):
        sample = {"template": template, "email": None, "lines": [], "result": None}
        query = mail_query(account.provider, template.sender_address, template.subject_pattern, since)
        message_id = next(iter(mail.search(query)), None)
        if message_id:
            email = mail.get(message_id)
            sample["email"] = email
            sample["lines"] = [mask_long_numbers(line) for line in email.lines[:40]]
            result = parse_email(email, own_names=user.own_names_list)
            sample["result"] = result if result.status == "parsed" else None
        sample["checked"] = template.id in tracked or sample["result"] is not None
        samples.append(sample)
    return render(request, "samples.html", account=account, samples=samples)


@router.post("/accounts/{account_id}/rules")
async def save_rules(
    request: Request, account_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    account = get_account(session, account_id, user)
    form = await request.form()
    backfill_days = max(1, min(int(form.get("backfill_days", 90)), 365))
    for template_id in form.getlist("template"):
        template = TEMPLATES.get(template_id)
        if template is None:
            continue
        rule = session.exec(
            select(TrackingRule).where(TrackingRule.email_account_id == account.id, TrackingRule.template_id == template_id)
        ).first()
        if form.get(f"track_{template_id}") == "yes":
            if rule is None:
                rule = TrackingRule(
                    user_id=user.id, email_account_id=account.id, template_id=template.id, source=template.source,
                    sender_address=template.sender_address, subject_pattern=template.subject_pattern,
                    parser_id=template.parser_id,
                )
            rule.enabled = True
            session.add(rule)
        elif rule is not None:
            session.delete(rule)
    session.commit()
    runner.start(backfill_days=backfill_days)
    flash(request, T["rules_saved"])
    return back("/")


# --- transactions ----------------------------------------------------------------


def _month_param(month: str | None) -> date:
    if month:
        try:
            return datetime.strptime(month, "%Y-%m").date()
        except ValueError:
            pass
    return month_start(lima_today())


FILTERS = {"all": "filter_all", "purchases": "filter_purchases", "people": "filter_people", "income": "filter_income",
           "excluded": "filter_excluded"}


def _matches(tx: Transaction, f: str, category: Category | None) -> bool:
    spending = counts_as_spending(tx, category)
    if f == "purchases":
        return spending and tx.counterparty_type == "business"
    if f == "people":
        return tx.counterparty_type == "person"
    if f == "income":
        return tx.type == "p2p_transfer_in"
    if f == "excluded":  # a refund linked to an expense does change spending, so it isn't here
        return not spending and not tx.refund_for_id
    return True


def _fold(text: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def bank_key(tx: Transaction) -> str:
    """Which bank (or, for manual entries, which payment method) a movement belongs to."""
    if tx.source == "Manual":
        return tx.instrument_label or tx.source
    return tx.source


@dataclass(frozen=True)
class Badge:
    """The small square that stands for a bank (monogram in its colors) or a payment method (icon)."""

    text: str = ""
    icon: str = ""  # name of an icon in _macros.html when there's no monogram
    bg: str = "var(--faint)"
    fg: str = "#FFFFFF"
    logo: str = ""  # URL of an image in static/banks/; shown instead of the monogram


# Monograms in each bank's colors. Not the real logos: those are trademarks.
BANK_BADGES = {
    "BCP": Badge("BCP", bg="#002A8D", fg="#FF7800"),
    "Interbank": Badge("IB", bg="#00843D"),
    "BBVA": Badge("BBVA", bg="#004481"),
    "Scotiabank": Badge("S", bg="#D81E05"),
    "Banbif": Badge("BB", bg="#1DA1F2"),
    "Yape": Badge("Y", bg="#742284"),
    "Plin": Badge("P", bg="#0078A8"),
}
METHOD_BADGES = {  # manual entries, by payment method
    "Efectivo": Badge(icon="cash", bg="#2E7D4F"),
    "Yape / Plin": Badge(icon="phone", bg="#6A3FA0"),
    "Tarjeta": Badge(icon="card", bg="#4A5260"),
    "Otro": Badge(icon="dots", bg="#6E7480"),
}


BANK_LOGO_DIR = STATIC_DIR / "banks"
LOGO_TYPES = (".svg", ".png", ".webp", ".jpg", ".jpeg")


def logo_for(bank: str) -> str:
    """URL of static/banks/<name>.svg|png|webp|jpg, where <name> is the bank in lowercase letters and
    digits only ("BCP" -> bcp.png, "Yape / Plin" -> yapeplin.png). Empty if there's no such file."""
    stem = re.sub(r"[^a-z0-9]", "", bank.casefold())
    for ext in LOGO_TYPES:
        if stem and (BANK_LOGO_DIR / f"{stem}{ext}").is_file():
            return f"/static/banks/{stem}{ext}"
    return ""


def badge_for(bank: str) -> Badge:
    logo = logo_for(bank)
    if bank in BANK_BADGES:
        return replace(BANK_BADGES[bank], logo=logo)
    if bank in METHOD_BADGES:
        return replace(METHOD_BADGES[bank], logo=logo)
    if logo:
        return Badge(logo=logo)
    letters = "".join(w[0] for w in bank.split() if w[:1].isalnum())[:3].upper()
    return Badge(letters or "?")


@dataclass
class CardLine:
    """One card or account inside a bank: shown in the detail card when that bank is chosen."""

    last4: str | None
    total: Totals
    count: int


@dataclass
class BankSummary:
    key: str  # "BCP", "Interbank", "Efectivo"
    total: Totals  # spending only
    count: int  # every movement, spending or not
    share: float = 0.0  # % of the month's spending
    skipped: int = 0  # movements that don't count as spending (excluded, own accounts, received...), refunds aside
    cards: list[CardLine] = field(default_factory=list)

    @property
    def badge(self) -> Badge:
        return badge_for(self.key)

    @property
    def last4s(self) -> list[str]:
        return [c.last4 for c in self.cards if c.last4]


def bank_summaries(txs: list[Transaction], by_id: dict[int, Category], month_total: Totals) -> list[BankSummary]:
    banks: dict[str, BankSummary] = {}
    cards: dict[tuple[str, str | None], CardLine] = {}
    for tx in txs:
        key = bank_key(tx)
        bank = banks.get(key) or banks.setdefault(key, BankSummary(key, Totals(), 0))
        card = cards.get((key, tx.instrument_last4))
        if card is None:
            card = cards[(key, tx.instrument_last4)] = CardLine(tx.instrument_last4, Totals(), 0)
            bank.cards.append(card)
        bank.count += 1
        card.count += 1
        if counts_as_spending(tx, by_id.get(tx.category_id)):
            bank.total.add(tx)
            card.total.add(tx)
        elif not tx.refund_for_id:
            bank.skipped += 1
    whole = month_total.pen or Decimal("1")
    for bank in banks.values():
        bank.share = float(bank.total.pen / whole * 100)
        bank.cards.sort(key=lambda c: (c.total.pen, c.count), reverse=True)
    return sorted(banks.values(), key=lambda b: (b.total.pen, b.count), reverse=True)


@router.get("/transactions", response_class=HTMLResponse)
def transactions_page(
    request: Request, month: str | None = None, q: str = "", f: str = "all", bank: str = "",
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    start = _month_param(month)
    end = next_month(start)
    f = f if f in FILTERS else "all"
    txs = session.exec(
        select(Transaction)
        .where(Transaction.user_id == user.id, Transaction.occurred_at >= lima_start(start),
               Transaction.occurred_at < lima_start(end))
        .order_by(Transaction.occurred_at.desc())
    ).all()
    by_id = {c.id: c for c in categories_for(session, user.id)}
    totals = Totals()
    for tx in txs:
        if counts_as_spending(tx, by_id.get(tx.category_id)):
            totals.add(tx)
    banks = bank_summaries(txs, by_id, totals)
    bank = bank if any(b.key == bank for b in banks) else ""
    needle = _fold(q.strip())
    shown = [
        tx for tx in txs
        if _matches(tx, f, by_id.get(tx.category_id))
        and (not bank or bank_key(tx) == bank)
        and (not needle or needle in _fold(f"{tx.merchant} {tx.merchant_raw} {tx.notes or ''}"))
    ]
    q = q.strip()
    month_param = start.strftime("%Y-%m")

    def link(**changes: str) -> str:
        """This page's URL with the current month, filter, bank and search, plus `changes`."""
        params = {"month": month_param, "f": f, "bank": bank, "q": q, **changes}
        return "/transactions?" + urlencode({k: v for k, v in params.items() if v and v != "all"})

    prev_start = month_start(start - timedelta(days=1))
    today = lima_today()
    selected = next((b for b in banks if b.key == bank), None)
    return render(
        request, "transactions.html",
        groups=group_by_day(shown, by_id), count=len(txs), by_id=by_id, month_totals=totals,
        notes=refunds.link_notes(session, shown),
        q=q, f=f, filters=[(key, T[label]) for key, label in FILTERS.items()],
        banks=banks, bank=bank, selected=selected, link=link,
        skipped=selected.skipped if selected else sum(b.skipped for b in banks),
        needs_review=count_needs_review(session, user.id),
        month=start, month_title=strings.fmt_month_title(start, today),
        prev_month=prev_start.strftime("%Y-%m"), prev_label=strings.fmt_month_short(prev_start),
        next_month=end.strftime("%Y-%m"), next_label=strings.fmt_month_short(end),
        has_next=start < month_start(today), is_current=start == month_start(today),
        all_badge=Badge(icon="all", bg="var(--accent)", fg="var(--on-accent)"),
    )


FORM_FIELDS = ("amount", "when")  # the ones that can be left empty or wrong


def _render_new(request: Request, session: Session, user: User, values: dict | None = None,
                errors: dict[str, str] | None = None) -> HTMLResponse:
    """The "Agregar gasto" form; after a failed save, with what was typed and what's wrong."""
    errors = errors or {}
    rate = fx.rate_for(session, lima_today())
    names = [T["field_names"][k] for k in FORM_FIELDS if k in errors]
    picked = (values or {}).get("refund_for_id")
    picked_tx = session.get(Transaction, picked) if picked else None
    response = render(
        request, "new.html", categories=categories_for(session, user.id),
        refund_picked=_expense_option(picked_tx) if picked_tx and picked_tx.user_id == user.id else None,
        fx_rate=f"{rate:.3f}" if rate else None, now_local=datetime.now(LIMA_TZ).strftime("%Y-%m-%dT%H:%M"),
        values=values or {}, errors=errors,
        summary=T["form_summary"].format(fields=strings.join_es(names)) if names else "",
        messages={k: T[k] for k in ("amount_missing", "amount_bad", "when_missing")}
        | {"names": T["field_names"], "summary": T["form_summary"]},
        quick={k.removeprefix("quick_"): v for k, v in T.items() if k.startswith("quick_")},
    )
    if errors:
        response.status_code = 400
    return response


def _quick_payload(session: Session, user: User, entry: QuickEntry) -> dict:
    """What the form needs to fill itself from a parsed phrase. Pieces the phrase didn't say are null."""
    today = lima_today()
    category_id = None
    if entry.merchant:  # a "always categorize <merchant> as <category>" the person saved wins
        rule = user_rule_for(session, user.id, entry.merchant)
        category_id = rule.category_id if rule else None
    if category_id is None and entry.category:
        category_id = category_id_by_name(session, user.id, entry.category)
    category = session.get(Category, category_id) if category_id else None
    return {
        "amount": f"{entry.amount:.2f}" if entry.amount is not None else None,
        "currency": entry.currency,
        "merchant": entry.merchant,
        "category_id": category_id,
        "category_label": strings.category_name(category.name) if category else None,
        "method": entry.method if entry.method in PAY_METHODS else None,
        "kind": entry.kind,
        "when": entry.when.strftime("%Y-%m-%dT%H:%M") if entry.when else None,
        # Same key = same thing said, so a later hand edit of the field isn't overwritten.
        "when_key": (entry.when.strftime("%Y-%m-%dT%H:%M") if entry.when_has_time else entry.when.strftime("%Y-%m-%d"))
        if entry.when else None,
        "when_label": (strings.fmt_when(entry.when, today) if entry.when_has_time
                       else strings.fmt_day_only(entry.when.date(), today)) if entry.when else None,
        "notes": [T["quick_warnings"][w] for w in entry.warnings if w in T["quick_warnings"]],
    }


@router.post("/transactions/quick-parse")
def quick_parse(text: str = Form(""), user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Understand one phrase for the "Agregar gasto" form. Read-only: nothing is saved, and the
    phrase is not logged (POST, so it stays out of the access log's URLs)."""
    return JSONResponse(_quick_payload(session, user, parse_quick_entry(text)), headers={"Cache-Control": "no-store"})


@router.get("/transactions/new", response_class=HTMLResponse)
def new_transaction(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    return _render_new(request, session, user)


def _parse_day(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _expense_option(tx: Transaction) -> dict:
    """One expense in the "unir a un gasto" pickers."""
    left = refunds.left_to_pay_back(tx)
    card = f"••{tx.instrument_last4}" if tx.instrument_last4 else (tx.instrument_label or tx.source)
    return {
        "id": tx.id, "merchant": tx.merchant, "time": strings.fmt_time(tx.occurred_at), "card": card,
        "amount": format_money(tx.pen_amount, "PEN"), "left_cents": left,
        # Only worth saying once something was paid back; until then it's the amount itself.
        "left": (T["refund_all_back"] if not left
                 else T["refund_left"].format(left=refunds.soles(left)) if tx.refunded_cents else ""),
    }


def _refund_context(session: Session, user: User, tx: Transaction, day: str | None) -> dict:
    """What the detail screen needs to show or change a refund link, from either side."""
    today = lima_today()
    if refunds.is_income(tx):
        linked_to = session.get(Transaction, tx.refund_for_id) if tx.refund_for_id else None
        if linked_to is not None or tx.is_excluded or tx.soles_cents is None:
            return {"linked_to": linked_to}
        pick = min(_parse_day(day) or refunds.local_day(tx), today)
        return {
            "pick_day": pick, "prev_day": pick - timedelta(days=1),
            "next_day": pick + timedelta(days=1) if pick < today else None,
            "options": [_expense_option(e) for e in refunds.expenses_on(session, user.id, pick)],
            "open": day is not None,
        }
    if not refunds.can_be_refunded(session, tx):
        return {}
    return {
        "paid_back": refunds.refunds_of(session, tx),
        "free": refunds.free_incomes(session, user.id),
        "can_refund": True,
    }


@router.get("/transactions/linkable")
def linkable_expenses(
    day: str = "", user: User = Depends(current_user), session: Session = Depends(get_session)
) -> JSONResponse:
    """Agregar ingreso: the expenses of a day an income can be linked to."""
    pick = _parse_day(day)
    if pick is None or pick > lima_today():
        return JSONResponse({"expenses": []}, headers={"Cache-Control": "no-store"})
    options = [_expense_option(e) for e in refunds.expenses_on(session, user.id, pick)]
    return JSONResponse({"expenses": options}, headers={"Cache-Control": "no-store"})


@router.get("/transactions/{tx_id}", response_class=HTMLResponse)
def transaction_detail(
    request: Request, tx_id: int, day: str | None = None,
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    tx = get_transaction(session, tx_id, user)
    email = session.get(EmailMessage, tx.email_message_id) if tx.email_message_id else None
    account = session.get(EmailAccount, email.email_account_id) if email else None
    categories = categories_for(session, user.id)
    current = next((c for c in categories if c.id == tx.category_id), None)
    return render(request, "detail.html", tx=tx, email=email, account=account, categories=categories,
                  current=current, ask=bool(request.query_params.get("ask")) and current is not None,
                  refund=_refund_context(session, user, tx, day))


@router.post("/transactions/{tx_id}/link")
def link_refund(
    request: Request, tx_id: int, expense_id: int | None = Form(None), day: str = Form(""),
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    """From an income: it pays back part of this expense."""
    income = get_transaction(session, tx_id, user)
    here = f"/transactions/{income.id}" + (f"?{urlencode({'day': day})}" if day else "")
    if expense_id is None:
        flash(request, T["refund_err_pick"], "error")
        return back(here)
    expense = get_transaction(session, expense_id, user)
    try:
        refunds.link(session, income, expense)
    except refunds.LinkError as exc:
        flash(request, str(exc), "error")
        return back(here)
    flash(request, T["refund_linked"].format(merchant=expense.merchant))
    return back(f"/transactions/{income.id}")


@router.post("/transactions/{tx_id}/unlink")
def unlink_refund(
    request: Request, tx_id: int, back_to: str = Form("income"),
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    income = get_transaction(session, tx_id, user)
    expense_id = income.refund_for_id
    refunds.unlink(session, income)
    flash(request, T["refund_unlinked"])
    return back(f"/transactions/{expense_id if back_to == 'expense' and expense_id else income.id}")


@router.post("/transactions/{tx_id}/refunds")
def add_refunds(
    request: Request, tx_id: int, income_ids: list[int] = Form([]),
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    """From an expense: these incomes were other people's share of it."""
    expense = get_transaction(session, tx_id, user)
    here = f"/transactions/{expense.id}"
    if not income_ids:
        flash(request, T["refund_err_pick"], "error")
        return back(here)
    incomes = [get_transaction(session, income_id, user) for income_id in dict.fromkeys(income_ids)]
    # All or nothing: check the whole set against what's left before linking any.
    left = refunds.left_to_pay_back(expense)
    try:
        for income in incomes:
            refunds.check(session, income, expense)
        wanted = sum(i.soles_cents or 0 for i in incomes if i.refund_for_id != expense.id)
        if wanted > left:
            raise refunds.LinkError(T["refund_err_too_much"].format(merchant=expense.merchant,
                                                                     left=refunds.soles(left)))
        for income in incomes:
            refunds.link(session, income, expense)
    except refunds.LinkError as exc:
        flash(request, str(exc), "error")
        return back(here)
    n = len(incomes)
    flash(request, T["refund_added_1"] if n == 1 else T["refund_added"].format(n=n))
    return back(here)


@router.post("/transactions/{tx_id}/category")
def change_category(
    request: Request, tx_id: int, category_id: int = Form(...), back_to: str = Form("list"),
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    tx = get_transaction(session, tx_id, user)
    check_category(session, category_id, user)
    changed = tx.category_id != category_id
    set_category(session, tx, category_id)
    return back(f"/transactions/{tx.id}" + ("?ask=1" if changed else ""))


@router.post("/transactions/{tx_id}/always")
def always_categorize(
    request: Request, tx_id: int, back_to: str = Form("/transactions"),
    user: User = Depends(current_user), session: Session = Depends(get_session),
):
    tx = get_transaction(session, tx_id, user)
    n = set_category(session, tx, tx.category_id, always_for_merchant=True)
    category = session.get(Category, tx.category_id)
    flash(request, T["always_saved"].format(n=n, merchant=tx.merchant, category=strings.category_name(category.name)))
    return back(back_to if back_to.startswith("/") and not back_to.startswith("//") else "/transactions")


@router.post("/transactions/{tx_id}/exclude")
def toggle_exclude(
    request: Request, tx_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    tx = get_transaction(session, tx_id, user)
    tx.is_excluded = not tx.is_excluded
    session.add(tx)
    session.flush()
    refunds.refresh(session, tx.refund_for_id)  # an excluded refund stops lowering its expense
    session.commit()
    return back(request.headers.get("referer") or f"/transactions/{tx.id}")


@router.post("/transactions/{tx_id}/notes")
def save_notes(
    tx_id: int, notes: str = Form(""), user: User = Depends(current_user), session: Session = Depends(get_session)
):
    tx = get_transaction(session, tx_id, user)
    tx.notes = notes.strip() or None
    session.add(tx)
    session.commit()
    return back(f"/transactions/{tx.id}")


@router.post("/transactions/{tx_id}/delete")
def delete_manual(
    request: Request, tx_id: int, user: User = Depends(current_user), session: Session = Depends(get_session)
):
    tx = get_transaction(session, tx_id, user)
    if not tx.is_manual:
        raise HTTPException(400, "only manual entries can be deleted; exclude bank ones instead")
    month = tx.occurred_at.astimezone(LIMA_TZ).strftime("%Y-%m")
    refunds.before_delete(session, tx)
    session.delete(tx)
    session.commit()
    flash(request, T["deleted"])
    return back(f"/transactions?month={month}")


@router.post("/transactions/manual")
def add_manual(
    request: Request,
    amount: str = Form(""),
    currency: str = Form("PEN"),
    merchant: str = Form(""),
    category_id: int | None = Form(None),
    when: str = Form(""),
    day: date | None = Form(None),
    at: str = Form(""),
    method: str = Form(""),
    notes: str = Form(""),
    kind: str = Form("expense"),
    refund_for_id: int | None = Form(None),
    refund_day: str = Form(""),
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    income = kind == "income"  # money received: kept in the list, never counted as spending
    if category_id is None or income:
        category_id = category_id_by_name(session, user.id, "Other")
    check_category(session, category_id, user)
    currency = "USD" if currency == "USD" else "PEN"
    errors: dict[str, str] = {}
    money = None
    if not amount.strip():
        errors["amount"] = T["amount_missing"]
    else:
        try:
            money = parse_money(f"{'S/' if currency == 'PEN' else 'US$'} {amount.strip()}")
            if money.amount <= 0:
                raise MoneyParseError("not positive")
        except MoneyParseError:
            errors["amount"] = T["amount_bad"]
    if not when and day is None:
        errors["when"] = T["when_missing"]
    expense = get_transaction(session, refund_for_id, user) if income and refund_for_id else None

    def form_again(errors: dict[str, str]) -> HTMLResponse:
        values = {"amount": amount.strip(), "currency": currency, "merchant": merchant.strip(),
                  "category_id": category_id, "method": method, "when": when, "kind": "income" if income else "expense",
                  "refund_for_id": expense.id if expense else None, "refund_day": refund_day}
        return _render_new(request, session, user, values, errors)

    if errors:
        return form_again(errors)
    occurred_at = _manual_time(when, day, at)
    category = session.get(Category, category_id)
    # The detail is optional: without it the list shows the category ("Transporte") or "Ingreso".
    name = merchant.strip()[:100] or (T["income_fallback"] if income else strings.category_name(category.name))
    tx = Transaction(
        user_id=user.id, source="Manual", type="p2p_transfer_in" if income else "manual",
        amount_cents=to_cents(money.amount), currency=money.currency, merchant=name, merchant_raw="",
        category_id=category_id, counterparty_type="business",
        instrument_label=method if method in PAY_METHODS else None,
        occurred_at=occurred_at, is_manual=True, notes=notes.strip() or None,
    )
    if tx.currency == "USD":
        rate = fx.rate_for(session, occurred_at.date())
        if rate:
            fx.apply_rate(tx, rate)
    if expense is not None:  # "¿Es una devolución?": checked before anything is saved
        try:
            refunds.check(session, tx, expense)
        except refunds.LinkError as exc:
            return form_again({"refund": str(exc)})
    session.add(tx)
    session.commit()
    if expense is not None:
        refunds.link(session, tx, expense)
    flash(request, T["income_added"] if income else T["manual_added"])
    return back(f"/transactions?month={occurred_at:%Y-%m}#tx-{tx.id}")


def _manual_time(when: str, day: date | None, at: str) -> datetime:
    """'2026-11-21T14:30' from the form (Lima time); older forms send day + time."""
    try:
        if when:
            return datetime.fromisoformat(when).replace(tzinfo=LIMA_TZ)
        clock = time.fromisoformat(at) if at else time(12, 0)
        return datetime.combine(day or lima_today(), clock, tzinfo=LIMA_TZ)
    except ValueError:
        return datetime.now(LIMA_TZ).replace(second=0, microsecond=0)


# --- emails that couldn't be read ------------------------------------------------


@router.get("/review", response_class=HTMLResponse)
def review(request: Request, user: User = Depends(current_user), session: Session = Depends(get_session)):
    rows = session.exec(
        select(EmailMessage, EmailAccount)
        .join(EmailAccount, EmailAccount.id == EmailMessage.email_account_id)
        .where(EmailAccount.user_id == user.id, EmailMessage.parse_status.in_(["error", "unparsed"]))
        .order_by(EmailMessage.received_at.desc())
    ).all()
    return render(request, "review.html", rows=rows)
