"""Проверка CMS-подписи через NCANode: страница /verify."""
from __future__ import annotations

import json

import ncanode
from pages_common import unread_count
from views import chip, esc, fmt_dt, layout, page_head, short_hash

SIGNER_STATUS = {
    "VALID": ("Валидна", "s-closed"),
    "INVALID": ("Невалидна", "s-rejected"),
    "INDETERMINATE": ("Не определена", "s-rework"),
}


def _status_chip(status: str | None) -> str:
    key = str(status or "").upper()
    label, tone = SIGNER_STATUS.get(key, (key or "—", "s-draft"))
    return chip(label, tone)


def _revocations_html(revocations: list[dict]) -> str:
    if not revocations:
        return '<span class="muted small">проверка отзыва не выполнялась</span>'
    out = []
    for r in revocations:
        by = r.get("by") or "—"
        if r.get("revoked"):
            when = f' · {fmt_dt(r.get("revocation_time"))}' if r.get("revocation_time") else ""
            out.append(f'<span class="badge s-rejected">{esc(by)}: отозван{esc(when)}</span>')
            continue
        reason = r.get("reason") or ""
        if not reason or reason.lower() in {"ok", "good", "active"}:
            out.append(chip(f"{by}: не отозван", "s-closed"))
        else:
            out.append(chip(f"{by}: {reason}", "s-rework"))
    return " ".join(out)


def _cert_block(cert: dict) -> str:
    dates = f'{fmt_dt(cert.get("not_before"))} — {fmt_dt(cert.get("not_after"))}'
    return (
        '<div class="table-wrap"><table class="table"><thead><tr>'
        "<th>Субъект</th><th>Издатель (УЦ)</th><th>Серийный номер</th><th>Срок действия</th>"
        "<th>Назначение / алгоритм</th><th>Отзыв</th></tr></thead><tbody><tr>"
        f'<td><b>{esc(cert.get("subject") or "—")}</b>'
        + (f'<div class="muted small">{esc(cert.get("subject_dn"))}</div>' if cert.get("subject_dn") else "")
        + "</td>"
        f'<td>{esc(cert.get("issuer") or "—")}'
        + (f'<div class="muted small">{esc(cert.get("issuer_dn"))}</div>' if cert.get("issuer_dn") else "")
        + "</td>"
        f'<td><code>{esc(cert.get("serial") or "—")}</code></td>'
        f'<td class="nowrap">{esc(dates)}</td>'
        f'<td>{esc(cert.get("key_usage") or "—")}<div class="muted small">{esc(cert.get("sign_alg") or "")}</div></td>'
        f'<td>{_revocations_html(cert.get("revocations") or [])}</td>'
        "</tr></tbody></table></div>"
    )


def _result_html(report: dict, checks: list[str]) -> str:
    valid = bool(report.get("valid"))
    checked = ", ".join(checks) if checks else "без проверки отзыва (только подпись, цепочка и срок)"
    if valid:
        banner = (
            '<div class="flash flash-ok"><b>Подпись валидна.</b> NCANode подтвердил CMS-подпись: '
            'криптографическая подпись, цепочка сертификатов до доверенного корня и срок действия. '
            f'Проверка отзыва: {esc(checked)}.</div>'
        )
    else:
        banner = (
            '<div class="flash flash-err"><b>Подпись не подтверждена.</b> NCANode вернул valid=false — '
            'причины указаны в статусах подписантов ниже. '
            f'Проверка отзыва: {esc(checked)}.</div>'
        )
    blocks = []
    for idx, s in enumerate(report.get("signers") or [], 1):
        meta = [f'Подписант {idx}', _status_chip(s.get("status"))]
        if s.get("sub_indication"):
            meta.append(f'<span class="badge s-draft">{esc(s.get("sub_indication"))}</span>')
        if s.get("ades_level"):
            meta.append(chip(f'CAdES {s.get("ades_level")}', "s-draft"))
        dl = [
            f'<dt>Сообщение</dt><dd>{esc(s.get("message") or "—")}</dd>',
            f'<dt>Лучшее время подписи</dt><dd>{esc(fmt_dt(s.get("best_signature_time")))}</dd>',
        ]
        tsp = s.get("tsp")
        if tsp:
            dl.append(f'<dt>Метка времени (TSP)</dt><dd>{esc(fmt_dt(tsp.get("gen_time")))} · TSA: '
                      f'{esc(tsp.get("tsa") or "—")} · сер. {esc(tsp.get("serial") or "—")}</dd>')
        else:
            dl.append('<dt>Метка времени (TSP)</dt><dd class="muted">в CMS отсутствует</dd>')
        certs = "".join(_cert_block(c) for c in s.get("certificates") or [])
        blocks.append(
            '<div class="card package-card"><div class="package-head"><div><h3>'
            + " ".join(meta) + "</h3></div></div>"
            f'<dl class="dl dl-inline">{"".join(dl)}</dl>{certs}</div>'
        )
    if not blocks:
        blocks.append('<div class="card"><p class="muted">NCANode не нашёл подписантов в CMS.</p></div>')
    raw = json.dumps(report, ensure_ascii=False, indent=2)
    raw_block = (
        '<details class="card"><summary>Ответ NCANode (JSON)</summary>'
        f'<pre class="json">{esc(raw)}</pre></details>'
    )
    return f'<div id="verify-result">{banner}{"".join(blocks)}{raw_block}</div>'


def verify_page(conn, user: dict, form: dict | None = None, result: dict | None = None,
                checks: list[str] | None = None, msg=None, err=None) -> str:
    form = form or {}
    cms_val = form.get("cms") or ""
    data_val = form.get("data") or ""
    data_b64 = bool(form.get("data_b64"))
    ocsp_on = bool(form.get("ocsp", True))
    crl_on = bool(form.get("crl", True))

    nc = ncanode.health()
    nc_chip = (chip("NCANode доступен", "s-closed") if nc["available"]
               else chip("NCANode недоступен", "s-rejected"))
    comps = "".join(
        chip(f"{name}: {status}", "s-closed" if str(status).upper() == "UP" else "s-rejected") + " "
        for name, status in (nc.get("components") or {}).items()
    ) or '<span class="muted small">нет данных о компонентах</span>'
    key_state = (chip("тестовый ключ найден", "s-closed") if ncanode.demo_key_available()
                 else chip("тестовый ключ не найден", "s-rework"))

    result_html = _result_html(result, checks or []) if result is not None else ""

    body = f"""
{page_head("Проверка ЭЦП через NCANode", "Серверная проверка CMS-подписи: подпись, цепочка сертификатов, срок действия, отзыв (OCSP/CRL), метка времени")}
{result_html}
<div class="grid2 sign-grid">
  <div class="card">
    <h3>Проверить CMS-подпись</h3>
    <form method="post" action="/verify" class="stack-sm">
      <label>CMS-подпись (base64)
        <textarea name="cms" rows="7" required spellcheck="false" autocomplete="off"
                  placeholder="MIIG… (base64 CMS/PKCS#7)">{esc(cms_val)}</textarea></label>
      <label>Подписанные данные — только для отсоединённой CMS (detached)
        <textarea name="data" rows="3" spellcheck="false" autocomplete="off"
                  placeholder="Оставьте пустым для CMS со встроенными данными">{esc(data_val)}</textarea></label>
      <label class="radio"><input type="checkbox" name="data_b64" value="1"{" checked" if data_b64 else ""}>
        Данные указаны в base64 (иначе считаются обычным текстом UTF-8)</label>
      <fieldset><legend>Проверка отзыва сертификата</legend>
        <label class="radio"><input type="checkbox" name="ocsp" value="1"{" checked" if ocsp_on else ""}> OCSP</label>
        <label class="radio"><input type="checkbox" name="crl" value="1"{" checked" if crl_on else ""}> CRL</label>
      </fieldset>
      <p class="muted small">NCANode вызывается сервером: <code>POST /cms/verify</code>. Закрытый ключ для проверки
      не нужен. Для реальных сертификатов НУЦ РК включайте OCSP и CRL; тестовый корень стенда не входит в PKI НУЦ РК,
      поэтому по OCSP его статус неизвестен, а по CRL считается не отозванным.</p>
      <button class="btn btn-primary">Проверить подпись</button>
    </form>
  </div>
  <div class="stack">
    <div class="card">
      <h3>Интеграция NCANode {nc_chip}</h3>
      <dl class="dl">
        <dt>Адрес сервиса</dt><dd><code>{esc(nc["url"])}</code></dd>
        <dt>Состояние</dt><dd>{esc(nc.get("status") or "—")} · {esc(nc.get("latency_ms"))} мс</dd>
        <dt>Компоненты</dt><dd>{comps}</dd>
        <dt>Демо-ключ стенда</dt><dd>{key_state} <span class="muted small">{esc(ncanode.demo_key_display())}</span></dd>
      </dl>
      {f'<div class="flash flash-err">{esc(nc.get("error"))}</div>' if nc.get("error") else ''}
      <p class="muted small">Если сервис не запущен: <code>./run_ncanode.sh</code> в корне проекта (нужна Java 17+).</p>
    </div>
    <div class="card"><h3>Что проверяет NCANode</h3>
      <ul class="steps-note">
        <li><b>Подпись CMS</b> — криптографическая корректность и совпадение хеша подписанных данных.</li>
        <li><b>Сертификат подписанта</b> — цепочка до доверенного корня НУЦ РК (или тестового корня стенда), срок действия, назначение ключа.</li>
        <li><b>Отзыв</b> — OCSP и/или CRL по выбору; результат по каждому источнику виден в карточке сертификата.</li>
        <li><b>Метка времени</b> — TSP-токен, если он встроен в подпись (CAdES-T/LT/LTA).</li>
      </ul>
      <p class="muted small">В промышленном контуре закрытые ключи пользователей на сервере не хранятся: подпись формируется
      на устройстве (NCALayer / eGov Mobile), а сервер проверяет полученную CMS через NCANode. Тестовый ключ стенда
      используется только в демо-режиме на странице подписания.</p>
    </div>
  </div>
</div>
"""
    return layout(user, "Проверка ЭЦП", body, active="verify", unread=unread_count(conn, user), msg=msg, err=err)
