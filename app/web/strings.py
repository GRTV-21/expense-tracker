"""UI text, in Spanish. Kept in one place so it can be translated later.

Data stays in English (category names, transaction types); this file maps them
to what the user sees.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from app.budget.forecast import AT_LIMIT, EARLY, HIGH_PACE, OVER, Forecast
from app.config import LIMA_TZ
from app.normalize.money import format_money

T = {
    "app_name": "Mis gastos",
    "nav_dashboard": "Resumen",
    "nav_transactions": "Movimientos",
    "nav_accounts": "Cuentas",
    "nav_add": "Agregar",
    "nav_home": "Inicio",
    "nav_budget": "Presupuesto",
    "nav_settings": "Ajustes",
    "add_expense": "Agregar gasto",
    "hello": "Hola, {name}",
    "hello_plain": "Hola",
    "sync_ago": "Sincronizar ahora (última: {ago})",
    "since_monday": "desde el lunes",
    "since_first": "desde el 1",
    "last_14_days": "Últimos 14 días",
    "average": "Promedio {amount}",
    "other_categories": "Otras {n} categorías",
    "unconverted": "+ US$ {amount} sin tipo de cambio",
    "unconverted_hint": "Algunas compras en dólares aún no tienen tipo de cambio (el BCRP no respondió). Se convierten en la próxima sincronización.",
    "unreadable_banner": "{n} correo(s) del banco no se pudieron leer",
    "search_placeholder": "Buscar comercio o persona",
    "search": "Buscar movimientos",
    "filter_all": "Todo",
    "filter_purchases": "Compras",
    "filter_people": "A personas",
    "filter_income": "Ingresos",
    "filter_excluded": "Excluidos",
    "filter_review": "Por revisar ({n})",
    "banks_strip": "Por banco",
    "cards_used": "Tarjetas y cuentas usadas",
    "no_card": "Sin tarjeta",
    "card_count": "{n} mov.",
    "card_all": "Todas",
    "movement": "movimiento",
    "banks_count": "{n} bancos o medios de pago",
    "share_of_month": "{pct}% de tu gasto del mes",
    "not_counted_1": "1 movimiento no suma al gasto",
    "not_counted": "{n} movimientos no suman al gasto",
    "month_nav": "Cambiar de mes",
    "tag_manual": "Manual",
    "tag_person": "A persona",
    "tag_income": "Ingreso",
    "tag_excluded": "Excluido",
    "tag_own": "Entre tus cuentas",
    "fx_meta": "TC {rate}",
    "no_rate": "sin TC",
    "budget_title": "Presupuesto",
    # Budget card on Inicio
    "budget_card_month": "Presupuesto de {month}",
    "budget_card_range": "Presupuesto del {start} al {end}",
    "budget_of": "de {amount}",
    "budget_of_word": "de",
    "budget_day_of": "Día {n} de {total}",
    "budget_projection": "Proyección: {amount}",
    "budget_no_projection": "Aún sin proyección",
    "budget_per_day": "Puedes gastar por día",
    "budget_days_left": "Quedan",
    "budget_last_day": "Último día",
    "budget_badges": {"early": "Recién empieza", "on_track": "En camino", "high_pace": "Ritmo alto",
                      "at_limit": "En el límite", "over": "Excedido"},
    "budget_unconverted": "Faltan convertir US$ {amount}: todavía no suman a tu presupuesto.",
    "budget_create": "Crea tu presupuesto para saber si vas bien este mes.",
    "budget_create_link": "Crear",
    "budget_edit": "Editar presupuesto",
    "budget_only_cats": "Tienes límites por categoría, pero no un monto total para el mes.",
    # Presupuesto screen
    "budget_period_now": "Periodo actual: del {start} al {end}",
    "budget_total_label": "Monto mensual",
    "budget_total_help": "Déjalo vacío si solo quieres límites por categoría.",
    "budget_start_label": "El periodo empieza el día",
    "budget_start_option": "{n} de cada mes",
    "budget_start_help": "Por ejemplo, el día que te pagan. En los meses más cortos empieza el último día.",
    "budget_cats_title": "Por categoría",
    "budget_optional": "Opcional",
    "budget_cat_empty": "Un límite por categoría te avisa en qué te estás pasando, sin tocar el total.",
    "budget_remove_limit": "Quitar",
    "budget_limit_removed": "Límite quitado.",
    "budget_removed": "Presupuesto borrado.",
    "budget_remove_all": "Borrar todo el presupuesto",
    "budget_remove_confirm": "¿Borrar tu presupuesto y todos tus límites por categoría? Tus movimientos no se tocan.",
    "budget_settings": "Configurar",
    "budget_settings_title": "Configurar presupuesto",
    "budget_empty_title": "Todavía no tienes un presupuesto",
    "budget_empty_text": "Define cuánto quieres gastar al mes y te decimos cómo vas: cuánto puedes gastar por día y en qué fecha llegarías a tu límite a este ritmo. También puedes poner un límite por categoría.",
    "budget_empty_cta": "Crear mi presupuesto",
    "budget_details": "Ver detalle",
    "budget_stat_spent": "Gastado",
    "budget_stat_left": "Te queda",
    "budget_stat_over": "Te pasaste por",
    "budget_stat_average": "Promedio por día",
    "budget_stat_projection": "Al cierre, a este ritmo",
    "budget_stat_limit": "Llegas al límite",
    "budget_stat_limit_none": "No a este ritmo",
    "budget_stat_today": "Ya llegaste",
    "budget_stat_early": "Aún sin datos",
    "budget_period_title": "Este periodo",
    "budget_period_range": "Del {start} al {end}",
    "budget_daily_title": "Gasto por día",
    "budget_daily_help": "La línea punteada es lo que puedes gastar por día para terminar dentro del presupuesto.",
    "budget_limits_title": "Límites por categoría",
    "budget_unlimited_title": "Sin límite",
    "budget_only_cats_detail": "Tienes límites por categoría, pero no un monto total para el mes. Ponlo en Configurar si quieres ver cómo vas en total.",
    "budget_cat_none_yet": "Todavía no gastaste en categorías con límite.",
    # Presupuesto, round two: how the month is going, panel / list of limits, the X
    "budget_month_title": "Cómo va el mes",
    "budget_chart_label": "Gasto acumulado del periodo frente al presupuesto",
    "budget_legend_spent": "Gastado",
    "budget_legend_ideal": "Ritmo ideal",
    "budget_legend_projection": "A este ritmo",
    "budget_chart_limit": "Límite {amount}",
    "budget_tile_spent": "Gastado",
    "budget_tile_spent_sub": "{pct}% de tu presupuesto",
    "budget_tile_left": "Te queda",
    "budget_tile_left_sub": "de {amount}",
    "budget_tile_over": "Te pasaste por",
    "budget_tile_pace": "Frente al ritmo ideal",
    "budget_tile_pace_below": "por debajo de lo que tocaba hoy",
    "budget_tile_pace_above": "por encima de lo que tocaba hoy",
    "budget_tile_pace_even": "justo en el ritmo ideal",
    "budget_tile_average": "Promedio por día",
    "budget_tile_average_sub": "Para cerrar bien: {amount} por día",
    "budget_tile_close": "Al cierre, a este ritmo",
    "budget_tile_close_room": "{amount} de margen",
    "budget_tile_close_over": "{amount} por encima del límite",
    "budget_tile_limit": "Llegas al límite",
    "budget_tile_limit_before": "{n} antes de que termine",
    "budget_tile_limit_last": "justo el último día",
    "budget_tile_limit_none": "Te alcanza hasta el final",
    "budget_tile_limit_now": "Ya llegaste",
    "budget_tile_limit_now_sub": "Todo lo nuevo se suma al exceso",
    "budget_tile_early": "Aún sin datos",
    "budget_tile_early_sub": "Faltan unos días para proyectar",
    "budget_limits_count": "{n} límites",
    "budget_limits_count_one": "1 límite",
    "budget_other_n": "Otras {n} categorías",
    "budget_x_aria": "Quitar el límite de {category}",
    "budget_x_help": "Con la X quitas el límite de esta pantalla. Para ponerlo de nuevo, ve a Configurar.",
    "budget_limit_removed_here": "Límite quitado. Para ponerlo de nuevo, ve a Configurar.",
    "budget_unlimited_count": "{n} categorías con gasto",
    "budget_set_limit": "Poner un límite",
    "budget_view_title": "Cómo ver los límites",
    "budget_view_help": "Así se muestran en la pantalla Presupuesto.",
    "budget_view_panel": "Panel con gráficos",
    "budget_view_list": "Lista simple",
    "budget_cat_left": "Te quedan {amount}",
    "budget_cat_over": "Te pasaste por {amount}",
    "budget_add_limit": "Agregar límite por categoría",
    "budget_new_category": "Categoría",
    "budget_new_choose": "Elige una categoría",
    "budget_new_limit": "Límite mensual",
    "budget_sum_note": "Tus límites suman {sum}, más que tu presupuesto de {total}. No es un error: cada límite es una guía por categoría.",
    "budget_how_title": "Cómo contamos",
    "budget_how_what": "Suma tus compras y tus pagos a personas. No suma lo que excluyes, las transferencias entre tus cuentas, el dinero que recibes ni las devoluciones.",
    "budget_how_installments": "Compras en cuotas: se cuenta la compra completa el día en que la haces.",
    "budget_how_usd": "Gastos en dólares: se muestran en soles con el tipo de cambio del día de la compra, que queda fijo. Si aún no hay tipo de cambio, esa compra no suma hasta que se convierta.",
    "budget_save": "Guardar presupuesto",
    "budget_saved": "Presupuesto guardado.",
    "budget_amount_bad": "Monto no válido. Escríbelo así: 2500.00",
    "budget_limit_bad": "Límite no válido. Escríbelo así: 600.00",
    "budget_new_need_limit": "Escribe el límite de esa categoría.",
    "budget_new_need_category": "Elige la categoría de ese límite.",
    "budget_form_error": "Revisa lo marcado en rojo.",
    # Budget messages (CLAUDE.md section 10)
    "budget_msg_on_track": "A este ritmo terminarás {period} en ~{projected} de {budget}. Puedes gastar ~{safe} por día.",
    "budget_msg_high_pace": "A este ritmo llegarás a tu límite el {date}, {before} antes de que termine el periodo.",
    "budget_msg_high_pace_last": "A este ritmo llegarás a tu límite el {date}, el último día del periodo.",
    "budget_msg_over": "Te pasaste de tu presupuesto por {amount}.",
    "budget_msg_at_limit": "Llegaste justo a tu límite de {budget}. Lo que gastes desde ahora lo pasa.",
    "budget_msg_early": "Aún es pronto para saber cómo terminará {period}. Por ahora puedes gastar ~{safe} por día.",
    "logout": "Salir",
    "signed_in_as": "Sesión iniciada como {email}",
    # Sign-in
    "login_title": "Entra para ver tus gastos",
    "login_button": "Entrar con Google",
    "login_microsoft": "Entrar con Microsoft",
    "login_microsoft_hint": "Hotmail, Outlook o Live",
    "login_help": "Solo pueden entrar las personas invitadas. Este paso solo usa tu nombre y correo para saber quién eres; el permiso para leer tu correo se pide después, aparte.",
    "login_ms_personal_only": "Por ahora solo se aceptan cuentas personales de Microsoft (Hotmail, Outlook.com, Live). Las de trabajo o estudios todavía no.",
    "login_not_invited": "La cuenta {email} no está invitada. Pídele a quien administra la app que la agregue.",
    "login_no_invites": "Falta la lista de invitados (ALLOWED_EMAILS en .env).",
    "login_not_verified": "Google no confirmó tu correo. Prueba con otra cuenta.",
    # Own names
    "own_names_title": "Tus nombres en el banco",
    "own_names_help": "Si te transfieres a ti mismo (por ejemplo, de Plin a tu propio Yape), el banco muestra tu nombre como destinatario. Escríbelo tal como aparece, separado por comas, para no contarlo como gasto.",
    "own_names_saved": "Nombres guardados. Se aplican a los correos nuevos.",
    "theme_title": "Apariencia",
    "theme_auto": "Automático",
    "theme_light": "Claro",
    "theme_dark": "Oscuro",
    "theme_help": "Automático sigue el modo de tu teléfono o computadora. Se guarda solo en este dispositivo.",
    "your_data": "Tus datos",
    "your_data_help": "Descarga todos tus movimientos en un archivo para Excel, o elimina tu cuenta y todo lo que la app guardó de ti.",
    "export_csv": "Descargar mis movimientos",
    "delete_account": "Eliminar mi cuenta",
    "delete_title": "Eliminar mi cuenta",
    "delete_lead": "Se borra todo lo que la app guardó de ti. No se puede deshacer.",
    "delete_what": "Qué se borra",
    "delete_movements": "{n} movimientos ({manual} agregados a mano)",
    "delete_accounts": "{n} correo(s) conectado(s). En Gmail también le quitamos el permiso a la app; en Outlook o Hotmail quítalo tú en account.live.com/consent/Manage.",
    "delete_rules": "Tus categorías elegidas ({n} regla(s) de «siempre categorizar») y tus nombres en el banco",
    "delete_not": "Qué no cambia",
    "delete_not_gmail": "Tus correos siguen en tu bandeja, intactos. La app nunca pudo borrarlos.",
    "delete_not_bank": "Tu banco y tus tarjetas no se enteran de nada.",
    "delete_not_back": "Si vuelves a entrar, empiezas de cero.",
    "delete_owner": "Eres quien administra la app. Tus invitados siguen usándola con sus propios datos; para quitarles el acceso, sácalos de ALLOWED_EMAILS en .env.",
    "delete_export_first": "Antes, descarga tus movimientos",
    "delete_confirm_label": "Para confirmar, escribe {word}",
    "delete_button": "Eliminar mi cuenta para siempre",
    "delete_wrong_word": "Escribe {word} para confirmar.",
    "delete_busy": "Hay una sincronización en curso. Intenta de nuevo en un minuto.",
    "delete_done": "Tu cuenta y todos tus datos se eliminaron.",
    "install_tip": "Para tenerla como app: en Android, menú de Chrome → «Instalar app». En iPhone, en Safari, botón Compartir → «Agregar a inicio».",
    "sync_now": "Sincronizar ahora",
    "syncing": "Sincronizando…",
    "sync_started": "Sincronización iniciada. Actualiza la página en unos segundos.",
    "sync_already_running": "Ya hay una sincronización en curso.",
    "last_sync": "Última sincronización",
    "never": "nunca",
    "today": "Hoy",
    "this_week": "Esta semana",
    "this_month": "Este mes",
    "movements": "movimientos",
    "daily_chart": "Gasto por día (últimos 30 días)",
    "daily_chart_short": "Gasto por día",
    "by_category_short": "Por categoría",
    "by_category": "Por categoría (este mes)",
    "by_card": "Por tarjeta o cuenta (este mes)",
    "recent": "Últimos movimientos",
    "see_all": "Ver todos",
    "no_data": "Todavía no hay movimientos.",
    "needs_review": "{n} correo(s) no se pudieron leer.",
    "review_link": "Revisar",
    "usd_note": "Los montos en dólares se muestran aparte (aún no convertimos US$ a S/).",
    # Accounts
    "accounts_title": "Cuentas de Gmail conectadas",
    "connect_gmail": "Conectar con Google",
    "connect_another": "Conectar otra cuenta de Gmail",
    "no_accounts": "Aún no conectaste ninguna cuenta. La app solo pide permiso de lectura: nunca puede enviar, borrar ni cambiar tus correos.",
    "status_active": "Activa",
    "status_needs_reauth": "Hay que volver a conectar",
    "status_disconnected": "Desconectada",
    "reconnect": "Reconectar",
    "reauth_hint": "Google vence el acceso cada ~7 días mientras la app está en modo de prueba.",
    "configure_banks": "Elegir bancos",
    "rescan": "Volver a buscar",
    "rescan_label": "Buscar de nuevo en los últimos",
    "rescan_help": "Por si faltan movimientos, por ejemplo después de reconectar. Lo que ya está no se duplica.",
    "rescan_started": "Buscando de nuevo en {email}, últimos {days} días. Actualiza la página en unos segundos.",
    "rescan_busy": "Hay una sincronización en curso. Intenta de nuevo en un minuto.",
    "rescan_needs_reauth": "Primero vuelve a conectar esta cuenta.",
    "rescan_no_banks": "Primero elige qué bancos seguir en esta cuenta.",
    "tracked": "Siguiendo",
    "none_tracked": "Ningún banco elegido todavía.",
    "disconnect": "Desconectar",
    "disconnect_delete_data": "Borrar también sus movimientos",
    "disconnect_confirm": "¿Desconectar esta cuenta? Se borra el acceso guardado.",
    "disconnected_ok": "Cuenta desconectada.",
    "disconnected_ok_ms": "Cuenta desconectada. Para quitarle también el permiso en Microsoft, entra a account.live.com/consent/Manage.",
    "connected_ok": "Cuenta {email} conectada.",
    "sign_in_error": "No se pudo conectar con Google: {error}",
    "scope_not_granted": "Para leer tus notificaciones, marca el permiso de lectura de Gmail en la pantalla de Google.",
    "ms_sign_in_error": "No se pudo conectar con Microsoft: {error}",
    "ms_scope_not_granted": "Para leer tus notificaciones, acepta el permiso para leer tu correo en la pantalla de Microsoft.",
    "ms_no_mailbox": "La cuenta de Microsoft {email} no tiene un buzón de Outlook. Conecta el correo donde te llegan las alertas del banco.",
    "account_other_provider": "{email} ya está conectado como {provider}.",
    "provider_names": {"gmail": "Gmail", "outlook": "Outlook"},
    "reauth_hint_ms": "Microsoft pide volver a entrar si pasan unos 90 días sin usar la app o si cambias tu contraseña.",
    "connect_gmail_button": "Conectar Gmail",
    "connect_outlook_button": "Conectar Outlook o Hotmail",
    "add_gmail": "Otro Gmail",
    "add_outlook": "Otro Outlook o Hotmail",
    "setup_missing": "Falta configurar la app: {error}",
    # Onboarding
    "onboarding_title": "¿De qué bancos recibes notificaciones en {email}?",
    "onboarding_tip": "Consejo: activa las notificaciones por correo de todas tus tarjetas, con el monto mínimo más bajo que permita tu banco (en BCP puedes elegirlo).",
    "scan_all": "Buscar todos",
    "next": "Siguiente",
    "samples_title": "¿Estos son tus correos de consumo?",
    "samples_help": "Buscamos un correo real reciente de cada tipo. Confirma los que sí son tus notificaciones.",
    "we_found": "Encontramos este correo",
    "parsed_as": "Lo leemos así",
    "not_found": "No encontramos correos de este tipo en los últimos 90 días.",
    "parse_failed": "Encontramos el correo, pero no pudimos leerlo. Igual puedes seguirlo; los que fallen aparecerán para revisar.",
    "yes_track": "Sí, seguir estos correos",
    "no_track": "No",
    "backfill": "Importar historial de los últimos",
    "days": "días",
    "save_and_import": "Guardar e importar",
    "rules_saved": "Listo. Estamos importando tus movimientos; tardará unos segundos.",
    # Transactions
    "transactions_title": "Movimientos",
    "date": "Fecha",
    "merchant": "Comercio / destinatario",
    "category": "Categoría",
    "amount": "Monto",
    "card": "Tarjeta / cuenta",
    "excluded": "Excluido",
    "exclude": "No contar en el gasto",
    "include": "Volver a contar",
    "details": "Detalle",
    "always_ask": "¿Categorizar siempre «{merchant}» como «{category}»?",
    "always_yes": "Sí, siempre",
    "always_saved": "Listo: {n} movimiento(s) de «{merchant}» ahora son «{category}».",
    "manual_title": "Agregar gasto manual",
    "new_title": "Agregar gasto",
    "new_title_income": "Agregar ingreso",
    "kind": "Tipo de movimiento",
    "kind_expense": "Gasto",
    "kind_income": "Ingreso",
    "cancel": "Cancelar",
    "currency_pen": "Soles (S/)",
    "currency_usd": "Dólares (US$)",
    "what_for": "Detalles (opcional)",
    "what_for_placeholder": "Ej.: menú, taxi, bodega",
    "how_paid": "Forma de pago",
    "pay_methods": ["Efectivo", "Yape / Plin", "Tarjeta", "Otro"],
    "when": "Fecha y hora",
    "when_chips": [("0", "Hoy"), ("1", "Ayer"), ("2", "Anteayer"), ("other", "Otra fecha")],
    "when_date": "Fecha",
    "cur_to_usd": "Cambiar a dólares",
    "cur_to_pen": "Cambiar a soles",
    "save_expense": "Guardar gasto",
    "save_income": "Guardar ingreso",
    # Quick entry: one phrase, spoken or typed, fills the form below it
    "quick_title": "Dilo con tus palabras",
    "quick_placeholder": "Ej.: Ayer gasté 25 soles en menú, pagué en efectivo",
    "quick_tip": "Dilo o escríbelo todo junto, por ejemplo: «ayer gasté 25 soles en menú, pagué en efectivo». Se llena solo y tú revisas antes de guardar.",
    "quick_help_label": "Cómo funciona",
    "quick_done": "Listo. Revisa los datos de abajo y toca «Guardar gasto».",
    "quick_nothing": "Todavía no entendí nada. Prueba así: «ayer gasté 25 soles en menú, pagué en efectivo».",
    "quick_failed": "No pude leer la frase ahora. Llena el formulario a mano.",
    "quick_mic": "Hablar o escribir",
    "quick_mic_stop": "Dejar de escuchar",
    "quick_listening": "Te escucho…",
    "quick_mic_privacy": "El micrófono usa el reconocimiento de voz del navegador (en Chrome lo procesa Google).",
    "quick_keyboard_hint": "Toca el micrófono del teclado y habla.",
    "quick_mic_errors": {
        "not-allowed": "No hay permiso para usar el micrófono. Puedes escribir la frase.",
        "service-not-allowed": "No hay permiso para usar el micrófono. Puedes escribir la frase.",
        "no-speech": "No te escuché. Toca el micrófono e inténtalo otra vez.",
        "audio-capture": "No encuentro el micrófono. Puedes escribir la frase.",
        "network": "No se pudo reconocer la voz (¿sin internet?). Puedes escribir la frase.",
        "generic": "No se pudo usar el micrófono. Puedes escribir la frase.",
    },
    "quick_slots": {"when": "Cuándo", "amount": "Monto", "what": "Detalle", "method": "Pago"},
    "quick_optional": "Opcional",
    "quick_missing": "Falta",
    "quick_ask": {"when": "¿Cuándo fue?", "what": "¿En qué gastaste?", "method": "¿Cómo pagaste?"},
    "quick_pick_date": "Elegir fecha",
    # What a suggestion adds to the phrase when tapped.
    "quick_suggest": {
        "when": [["Hoy", "hoy"], ["Ayer", "ayer"], ["Anteayer", "anteayer"]],
        "what": [["Menú", "en menú"], ["Taxi", "en taxi"], ["Bodega", "en la bodega"], ["Mercado", "en el mercado"]],
        "method": [["Efectivo", "pagué en efectivo"], ["Yape / Plin", "pagué con yape"],
                   ["Tarjeta", "pagué con tarjeta"], ["Otro", "pagué con otro medio"]],
    },
    "quick_warnings": {
        "multiple_amounts": "Dijiste más de un monto. Usé el primero; agrega los demás gastos uno por uno.",
        "bad_number": "No estoy seguro de ese número. Escribe el monto así: 25.50",
    },
    "fx_today": "Tipo de cambio de hoy (BCRP): S/ {rate} por dólar. Se guarda con este valor y no se recalcula después.",
    "fx_unknown": "Se convertirá a soles con el tipo de cambio del BCRP del día.",
    "manual_help": "Para lo que la app no ve: efectivo, Yape sin correo, etc.",
    "time": "Hora",
    "currency": "Moneda",
    "notes": "Notas",
    "add": "Agregar",
    "manual_added": "Gasto agregado.",
    "income_added": "Ingreso agregado.",
    "income_fallback": "Ingreso",
    "save": "Guardar",
    "delete": "Borrar",
    "deleted": "Movimiento borrado.",
    "bad_amount": "Monto no válido.",
    "amount_missing": "Escribe cuánto gastaste.",
    "amount_bad": "Monto no válido. Escríbelo así: 25.50",
    "when_missing": "Elige la fecha y la hora.",
    "field_names": {"amount": "el monto", "when": "la fecha"},
    "form_summary": "Te falta completar {fields}. Está marcado en rojo.",
    "prev_month": "Mes anterior",
    "next_month": "Mes siguiente",
    # Detail
    "detail_title": "Detalle del movimiento",
    "as_in_email": "Como figura en el correo",
    "original_amount": "Monto original",
    "fx_rate": "Tipo de cambio",
    "fx_rate_value": "S/ {rate} por dólar (BCRP)",
    "always_ask_html": "¿Siempre categorizar <strong>{merchant}</strong> como <strong>{category}</strong>?",
    "only_this_time": "Solo esta vez",
    "dont_count": "No contar como gasto",
    "dont_count_help": "Para pagos de tarjeta o entre tus cuentas",
    "movements_back": "Movimientos",
    # Refunds: money received linked to an expense (app/refunds.py)
    "refund_note_income": "Devolución de {merchant}",
    "refund_note_expense": "Te devolvieron {amount}",
    "refund_err_not_income": "Solo un ingreso se puede unir a un gasto.",
    "refund_err_not_spending": "Ese movimiento no cuenta como gasto, así que no se le puede unir una devolución.",
    "refund_err_no_rate": "Este ingreso todavía no tiene tipo de cambio. Únelo cuando se convierta a soles.",
    "refund_err_too_much": "Te devolverían más de lo que pagaste: a {merchant} solo le quedan {left} por devolver.",
    "refund_err_pick": "Elige un gasto de la lista.",
    "refund_section": "¿Es una devolución?",
    "refund_optional": "(opcional)",
    "refund_help": "Si alguien te pagó su parte de algo que pagaste tú, únelo a ese gasto: el gasto cuenta solo lo que pusiste tú.",
    "refund_day": "Día del gasto",
    "refund_prev_day": "Día anterior",
    "refund_next_day": "Día siguiente",
    "refund_none": "No unir a ningún gasto",
    "refund_no_expenses": "No hay gastos ese día.",
    "refund_loading": "Buscando gastos…",
    "refund_left": "quedan {left} por devolver",
    "refund_all_back": "ya te lo devolvieron todo",
    "refund_link_btn": "Unir a este gasto",
    "refund_linked_to": "Es la devolución de",
    "refund_unlink": "Quitar unión",
    "refund_linked": "Listo: el ingreso quedó unido a {merchant}.",
    "refund_unlinked": "Se quitó la unión. El gasto vuelve a contar completo.",
    "refunds_title": "Devoluciones",
    "refund_paid": "Pagaste",
    "refund_back": "Te devolvieron",
    "refund_yours": "Tu parte",
    "refund_add_title": "Unir un ingreso",
    "refund_add_help": "Elige los ingresos que fueron la parte de otros en este gasto.",
    "refund_no_free": "No tienes ingresos sueltos. Agrega uno con + → Ingreso y únelo desde ahí.",
    "refund_added_1": "Se unió 1 ingreso a este gasto.",
    "refund_added": "Se unieron {n} ingresos a este gasto.",
    "refund_remove": "Quitar",
    "type": "Tipo",
    "bank": "Banco",
    "operation_id": "N.º de operación",
    "processor": "Procesador de pago",
    "merchant_raw": "Texto original",
    "source_email": "Correo de origen",
    "manual_entry": "Ingresado a mano",
    "back": "← Volver",
    # Settings / onboarding (design: Conectar, Bancos, Confirmar)
    "settings_title": "Ajustes",
    "connected_accounts": "Cuentas conectadas",
    "connected": "Conectado",
    "expired_access": "El acceso venció",
    "step_of": "Paso {n} de 3",
    "connect_title": "Conecta el correo donde te llegan las alertas del banco",
    "connect_lead": "Leemos los correos de cada compra o transferencia y anotamos tus gastos solos.",
    "promise_readonly": "<strong>Solo lectura.</strong> No podemos enviar, borrar ni cambiar tus correos.",
    "promise_password": "<strong>Nunca te pedimos tu contraseña.</strong> Inicias sesión con Google o Microsoft.",
    "promise_last4": "Solo guardamos monto, comercio, fecha y los <strong>últimos 4 dígitos</strong> de tus tarjetas.",
    "connect_my_email": "Conectar mi correo",
    "connect_other_email": "Conectar otro correo",
    "banks_title": "¿De qué bancos te llegan alertas?",
    "banks_lead": "Elige todos los que uses. Luego te mostramos un correo real de cada uno para confirmar.",
    "scan_all_title": "Buscar en todos los bancos conocidos",
    "scan_all_help": "Por si recibes alertas de alguno que no marcaste",
    "tip_html": "<strong>Consejo:</strong> activa las alertas por correo de <strong>cada</strong> tarjeta y pon el monto mínimo lo más bajo posible. Lo que el banco no te avise, no lo vamos a ver.",
    "search_emails": "Buscar correos",
    "back_plain": "Atrás",
    "confirm_title": "¿Son estos tus avisos de compra?",
    "what_we_understood": "Lo que entendimos",
    "confirm_yes": "Sí, es mi aviso",
    "confirm_no": "No, no seguir este tipo",
    "confirm_note": "Si confirmas, seguiremos este tipo de correo y traeremos tus movimientos de los últimos días que elijas.",
    "kind_bank": "Banco",
    "kind_wallet": "Billetera",
    # Review
    "review_title": "Correos que no se pudieron leer",
    "review_help": "Son correos de tus bancos con un formato que la app aún no entiende. Hay que agregar o corregir un lector para ellos.",
    "subject": "Asunto",
    "account": "Cuenta",
    "reason": "Motivo",
    "no_parser": "Formato desconocido",
}

# Only for trying the category pickers (emoji); a custom category gets a dot.
CATEGORY_ICONS = {
    "Food & groceries": "🛒", "Restaurants & delivery": "🍽️", "Convenience stores": "🏪", "Transport": "🚕",
    "Shopping & clothing": "🛍️", "Subscriptions": "🔁", "Health & pharmacy": "💊", "Entertainment": "🎬",
    "Bills & services": "💡", "Transfers to people": "👤", "Cash withdrawals": "💵", "Other": "📦",
    "Own account transfers": "🔄",
}

CATEGORY_NAMES = {
    "Food & groceries": "Supermercado y comida",
    "Restaurants & delivery": "Restaurantes y delivery",
    "Convenience stores": "Tiendas de conveniencia",
    "Transport": "Transporte",
    "Shopping & clothing": "Compras y ropa",
    "Subscriptions": "Suscripciones",
    "Health & pharmacy": "Salud y farmacia",
    "Entertainment": "Entretenimiento",
    "Bills & services": "Servicios y recibos",
    "Transfers to people": "Transferencias a personas",
    "Cash withdrawals": "Retiros de efectivo",
    "Other": "Otros",
    "Own account transfers": "Entre mis cuentas (no es gasto)",
}

TYPE_NAMES = {
    "card_purchase": "Consumo con tarjeta",
    "debit_card_purchase": "Consumo con tarjeta de débito",
    "credit_card_purchase": "Consumo con tarjeta de crédito",
    "online_purchase": "Compra por internet",
    "p2p_transfer_out": "Pago a una persona",
    "p2p_transfer_in": "Dinero recibido",
    "own_account_transfer": "Transferencia entre mis cuentas",
    "cash_withdrawal": "Retiro de efectivo",
    "refund": "Devolución",
    "reversal": "Extorno",
    "fee": "Comisión",
    "manual": "Ingresado a mano",
}

_MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]
_WEEKDAYS_FULL = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_MONTHS_FULL = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                "setiembre", "octubre", "noviembre", "diciembre"]
_WEEKDAYS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def category_name(name: str | None) -> str:
    return CATEGORY_NAMES.get(name or "", name or "")


def type_name(value: str) -> str:
    return TYPE_NAMES.get(value, value)


def fmt_datetime(dt: datetime | None) -> str:
    if dt is None:
        return T["never"]
    dt = dt.astimezone(LIMA_TZ)
    return f"{_WEEKDAYS[dt.weekday()]} {dt.day} {_MONTHS[dt.month - 1]} {dt.year}, {dt:%H:%M}"


def fmt_day(d: date | str) -> str:
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return f"{d.day} {_MONTHS[d.month - 1]}"


def fmt_day_long(d: date) -> str:
    """'26 de noviembre'."""
    return f"{d.day} de {_MONTHS_FULL[d.month - 1]}"


def soles0(amount: Decimal) -> str:
    """'S/ 1,850' (whole soles, for messages where cents are noise)."""
    return f"S/ {amount.quantize(Decimal(1), rounding=ROUND_HALF_UP):,}"


def days_n(n: int) -> str:
    return f"{n} día" if n == 1 else f"{n} días"


def budget_message(fc: Forecast, whole_month: bool) -> str:
    """The sentence under the budget card (CLAUDE.md section 10)."""
    period = "el mes" if whole_month else "el periodo"
    budget = format_money(fc.budget, "PEN")
    if fc.status == OVER:
        return T["budget_msg_over"].format(amount=format_money(fc.over_by, "PEN"))
    if fc.status == AT_LIMIT:
        return T["budget_msg_at_limit"].format(budget=budget)
    if fc.status == EARLY:
        return T["budget_msg_early"].format(period=period, safe=soles0(fc.safe_daily))
    if fc.status == HIGH_PACE and fc.limit_date is not None:
        when = fmt_day_long(fc.limit_date)
        if fc.days_before_end:
            return T["budget_msg_high_pace"].format(date=when, before=days_n(fc.days_before_end))
        return T["budget_msg_high_pace_last"].format(date=when)
    return T["budget_msg_on_track"].format(
        period=period, projected=soles0(fc.projected or Decimal(0)), budget=soles0(fc.budget), safe=soles0(fc.safe_daily))


def fmt_month(d: date) -> str:
    return f"{_MONTHS_FULL[d.month - 1].capitalize()} {d.year}"


def join_es(items: list[str]) -> str:
    """'a', 'a y b', 'a, b y c'."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " y " + items[-1]


def fmt_month_title(d: date, today: date) -> str:
    """'Noviembre', or 'Diciembre 2025' when it's not this year."""
    name = _MONTHS_FULL[d.month - 1].capitalize()
    return name if d.year == today.year else f"{name} {d.year}"


def fmt_month_short(d: date) -> str:
    """'Oct'."""
    return _MONTHS[d.month - 1].capitalize()


def fmt_time(dt: datetime) -> str:
    """'1:15 p. m.' (Lima time)."""
    dt = dt.astimezone(LIMA_TZ)
    hour = dt.hour % 12 or 12
    return f"{hour}:{dt.minute:02d} {'a. m.' if dt.hour < 12 else 'p. m.'}"


def fmt_day_title(d: date, today: date) -> str:
    """Day header in the movements list: 'Hoy, sábado 21', 'Ayer, viernes 20', 'Martes 17'."""
    name = f"{_WEEKDAYS_FULL[d.weekday()]} {d.day}"
    if d == today:
        return f"Hoy, {name}"
    if (today - d).days == 1:
        return f"Ayer, {name}"
    if d.year != today.year:
        return f"{name.capitalize()} {_MONTHS[d.month - 1]} {d.year}"
    return name.capitalize()


def fmt_when(dt: datetime, today: date) -> str:
    """Short date + time: 'Hoy 1:15 p. m.', 'Ayer 11:48 p. m.', '17 nov 9:02 a. m.'."""
    d = dt.astimezone(LIMA_TZ).date()
    if d == today:
        prefix = "Hoy"
    elif (today - d).days == 1:
        prefix = "Ayer"
    else:
        prefix = f"{d.day} {_MONTHS[d.month - 1]}" + (f" {d.year}" if d.year != today.year else "")
    return f"{prefix} {fmt_time(dt)}"


def fmt_day_only(d: date, today: date) -> str:
    """'Hoy', 'Ayer', '17 nov' or '17 nov 2025'."""
    if d == today:
        return "Hoy"
    if (today - d).days == 1:
        return "Ayer"
    return f"{d.day} {_MONTHS[d.month - 1]}" + (f" {d.year}" if d.year != today.year else "")


def fmt_long(dt: datetime, today: date) -> str:
    """'Hoy, 21 de noviembre · 9:02 a. m.' or '18 de noviembre de 2026 · 8:16 p. m.'."""
    d = dt.astimezone(LIMA_TZ).date()
    text = f"{d.day} de {_MONTHS_FULL[d.month - 1]}"
    if d == today:
        text = f"Hoy, {text}"
    elif (today - d).days == 1:
        text = f"Ayer, {text}"
    elif d.year != today.year:
        text = f"{text} de {d.year}"
    return f"{text} · {fmt_time(dt)}"


def fmt_header_date(d: date) -> str:
    """'Sábado 21 de noviembre'."""
    return f"{_WEEKDAYS_FULL[d.weekday()].capitalize()} {d.day} de {_MONTHS_FULL[d.month - 1]}"


def fmt_ago(dt: datetime | None, now: datetime) -> str:
    """'hace 12 min', 'hace 3 h', 'hace 2 días', 'nunca'."""
    if dt is None:
        return T["never"]
    minutes = int((now - dt).total_seconds() // 60)
    if minutes < 1:
        return "recién"
    if minutes < 60:
        return f"hace {minutes} min"
    if minutes < 24 * 60:
        return f"hace {minutes // 60} h"
    days = minutes // (24 * 60)
    return f"hace {days} día{'s' if days != 1 else ''}"


def initial(name: str | None) -> str:
    for ch in name or "":
        if ch.isalnum():
            return ch.upper()
    return "?"
