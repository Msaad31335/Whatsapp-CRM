"""Validated workbook intake shared by preview, import and future spreadsheet adapters."""

import csv
import io
import json
import re
import zipfile
from xml.etree.ElementTree import ParseError

from flask import Response, jsonify, request
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from werkzeug.utils import secure_filename

from core import audit, current_user, db, now
from policy import settings

MAX_ROWS, MAX_COLUMNS, MAX_FILE = 5000, 100, 8 * 1024 * 1024
HEADER_ALIASES = {
    "customer_name": "name",
    "lead_name": "name",
    "contact_name": "name",
    "full_name": "name",
    "customer": "name",
    "business_name": "company",
    "company_name": "company",
    "email_address": "email",
    "e_mail": "email",
    "customer_email": "email",
    "mobile": "phone",
    "mobile_number": "phone",
    "phone_number": "phone",
    "contact_number": "phone",
    "whatsapp_number": "phone",
    "customer_phone": "phone",
    "customer_category": "category",
    "customer_type": "category",
    "segment": "category",
    "kw": "capacity_kw",
    "system_capacity": "capacity_kw",
    "system_capacity_kw": "capacity_kw",
    "required_solar_system_capacity_kw": "capacity_kw",
    "required_capacity_kw": "capacity_kw",
    "electricity_consumption": "monthly_kwh",
    "monthly_consumption_kwh": "monthly_kwh",
    "estimated_project_value": "estimated_value",
    "project_value": "estimated_value",
    "estimated_project_value_pkr": "estimated_value",
    "estimated_value_pkr": "estimated_value",
    "customer_requirements": "requirements",
    "stage": "status",
    "sales_status": "status",
    "whatsapp_opt_in": "wa_opt_in",
    "whatsapp_consent": "wa_opt_in",
    "opt_out": "do_not_contact",
}

IMPORT_FIELDS = (
    "name",
    "company",
    "business_type",
    "phone",
    "email",
    "category",
    "capacity_kw",
    "monthly_kwh",
    "estimated_value",
    "requirements",
    "status",
    "do_not_contact",
    "won_value",
    "lost_reason",
)


def csv_rows(payload):
    from crm import CrmError

    try:
        encoding = "utf-16" if payload.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        decoded = payload.decode(encoding)
    except UnicodeError:
        raise CrmError("Save your CSV as UTF-8 or UTF-16, then try again.") from None
    try:
        dialect = csv.Sniffer().sniff(decoded[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    try:
        yield from csv.reader(io.StringIO(decoded, newline=""), dialect=dialect, strict=True)
    except csv.Error:
        raise CrmError("The CSV contains an invalid row or an oversized field.") from None


def xlsx_rows(payload):
    from crm import CrmError

    book = None
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            if len(entries) > 1500 or sum(entry.file_size for entry in entries) > 32 * 1024 * 1024:
                raise CrmError("The expanded workbook exceeds 32 MB or contains too many parts.")
        book = load_workbook(io.BytesIO(payload), read_only=True, data_only=True, keep_links=False)
        sheet = next((s for s in book.worksheets if s.sheet_state == "visible"), None)
        if not sheet:
            raise CrmError("Add a visible worksheet with the headers in row 1.")
        # Some spreadsheet exporters store incomplete dimensions. Inspect actual rows.
        sheet.reset_dimensions()
        yield from sheet.iter_rows(values_only=True)
    except CrmError:
        raise
    except (
        InvalidFileException,
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        IndexError,
        TypeError,
        OSError,
        EOFError,
        ParseError,
        RuntimeError,
        AttributeError,
    ):
        raise CrmError("The Excel workbook could not be read. Export it again as .xlsx or CSV.") from None
    finally:
        if book is not None:
            book.close()


def read_rows(file):
    from crm import CrmError

    if file is None or not file.filename:
        raise CrmError("Choose a CSV or .xlsx file.")
    suffix = file.filename.rsplit(".", 1)[-1].lower()
    if suffix not in ("csv", "xlsx"):
        raise CrmError("Choose a CSV or .xlsx file.")
    payload = file.stream.read(MAX_FILE + 1)
    if len(payload) > MAX_FILE:
        raise CrmError("Choose a file of 8 MiB or less.", 413)
    source = csv_rows(payload) if suffix == "csv" else xlsx_rows(payload)
    rows = []
    try:
        for row in source:
            if len(rows) >= MAX_ROWS + 20:
                raise CrmError("Use up to 5,000 data rows.")
            if len(row) > MAX_COLUMNS:
                raise CrmError("Use up to 100 columns.")
            rows.append([str(v) if v is not None else "" for v in row])
    finally:
        source.close()
    if not rows or not any(any(s.strip() for s in row) for row in rows):
        raise CrmError("The spreadsheet is empty.")
    return rows


def aliases(row):
    keys = [re.sub(r"[^a-z0-9]+", "_", str(s).strip().casefold()).strip("_") for s in row]
    mapping = {}
    for i, name in enumerate(keys):
        canonical = HEADER_ALIASES.get(name, name)
        if canonical in IMPORT_FIELDS and canonical not in mapping:
            mapping[canonical] = i
    return mapping


def locate_header(rows, header_row=None):
    from crm import CrmError

    if header_row not in (None, ""):
        try:
            index = int(header_row) - 1
            if not 0 <= index < min(len(rows), 20):
                raise ValueError()
            return index
        except (TypeError, ValueError):
            raise CrmError("Choose a header row among the first 20 rows.") from None

    def quality(row):
        found = aliases(row)
        return (
            int("name" in found and ("email" in found or "phone" in found)),
            len(found),
            sum(bool(s.strip()) for s in row),
        )

    return max(range(min(20, len(rows))), key=lambda idx: quality(rows[idx]))


def column_map(headers, raw):
    from crm import CrmError

    if raw in (None, ""):
        return aliases(headers)
    try:
        mapping = json.loads(raw)
    except ValueError:
        raise CrmError("Column mapping must be a JSON object.") from None
    if not isinstance(mapping, dict) or set(mapping) - set(IMPORT_FIELDS):
        raise CrmError("Select valid target fields.")
    if any(type(i) is not int or not 0 <= i < len(headers) for i in mapping.values()) or len(
        set(mapping.values())
    ) != len(mapping):
        raise CrmError("Each mapped field requires a different valid source column.")
    return mapping


def evaluate_intake(rows, header_index, mapping, owner, policy, commit=False):
    """Read already-decoded rows from any spreadsheet adapter; optional transaction-owned persistence."""
    from crm import CrmError, DuplicateLead, check_unique, closure_fields, insert_lead, normalized

    headers = rows[header_index]
    if len(rows) - header_index - 1 > MAX_ROWS:
        raise CrmError("Import up to 5,000 data rows at once.")
    mapped = "name" in mapping and ("email" in mapping or "phone" in mapping)
    if not mapped and commit:
        raise CrmError("Map the name and at least one phone or email column before importing.")
    previews, rejected, duplicate_count, invalid_count, valid_count = [], [], 0, 0, 0
    seen_email, seen_phone = set(), set()
    for index, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if not any(str(v).strip() for v in row):
            continue
        data = {k: row[i] if i < len(row) else "" for k, i in mapping.items()}
        item = {"row": index, "name": data.get("name", ""), "status": "valid", "reason": ""}
        try:
            if not mapped:
                raise CrmError("Map name and phone or email.")
            if any(v.strip() for v in row[len(headers) :]):
                raise CrmError("This row contains values beyond its header columns.")
            values = normalized(data, owner, policy=policy)
            closure_fields(data, values["status"])
            item.update(
                {
                    k: values[k]
                    for k in (
                        "name",
                        "category",
                        "score",
                        "score_reason",
                        "priority",
                        "classification_confidence",
                        "classification_reason",
                    )
                }
            )
            if (
                values["email"]
                and values["email"] in seen_email
                or values["phone"]
                and values["phone"] in seen_phone
            ):
                raise DuplicateLead()
            check_unique(values)
        except CrmError as exc:
            duplicate = isinstance(exc, DuplicateLead)
            duplicate_count += int(duplicate)
            invalid_count += int(not duplicate)
            item.update(status="duplicate" if duplicate else "invalid", reason=str(exc))
            rejected.append((index, str(exc), row))
        else:
            if commit:
                insert_lead(values, owner, data)
            seen_email.add(values["email"])
            seen_phone.add(values["phone"])
            valid_count += 1
        if len(previews) < 200:
            previews.append(item)
    return {
        "rows": previews,
        "valid": valid_count,
        "duplicates": duplicate_count,
        "invalid": invalid_count,
        "total": valid_count + duplicate_count + invalid_count,
    }, rejected


def safe_cell(value):
    text = str(value)
    return (
        "'" + text
        if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n"))
        else text
    )


def register_intake(bp):
    from crm import CrmError

    @bp.post("/api/import")
    @bp.post("/api/import/preview")
    def import_file():
        commit = request.path == "/api/import"
        file = request.files.get("file")
        rows = read_rows(file)
        index = locate_header(rows, request.form.get("header_row"))
        headers = rows[index]
        mapping = column_map(headers, request.form.get("mapping"))
        owner = current_user()["id"]
        result, rejected = evaluate_intake(rows, index, mapping, owner, settings(), commit)
        if not commit:
            return jsonify(
                **result, headers=headers, mapping=mapping, fields=IMPORT_FIELDS, header_row=index + 1
            )
        filename = secure_filename(file.filename)[:180] or "spreadsheet"
        batch = (
            db()
            .execute(
                "INSERT INTO imports(user_id,filename,imported,duplicates,invalid,created_at) VALUES(?,?,?,?,?,?)",
                (owner, filename, result["valid"], result["duplicates"], result["invalid"], now()),
            )
            .lastrowid
        )
        db().executemany(
            "INSERT INTO import_rejections(import_id,row_number,reason,values_json) VALUES(?,?,?,?)",
            [
                (batch, n, r, json.dumps({"headers": headers, "cells": vals}, ensure_ascii=False))
                for n, r, vals in rejected
            ],
        )
        audit(
            "leads.imported",
            f"Batch {batch}: imported {result['valid']}, duplicates {result['duplicates']}, invalid {result['invalid']}.",
        )
        return jsonify(
            import_id=batch,
            imported=result["valid"],
            duplicates=result["duplicates"],
            invalid=result["invalid"],
            errors=[{"row": n, "reason": r} for n, r, _ in rejected[:100]],
        )

    @bp.get("/api/import/history")
    def import_history():
        user = current_user()
        where, args = (" WHERE i.user_id=?", (user["id"],)) if user["role"] == "sales" else ("", ())
        rows = db().execute(
            "SELECT i.*,u.name AS user_name FROM imports i JOIN users u ON i.user_id=u.id"
            + where
            + " ORDER BY i.id DESC",
            args,
        )
        return jsonify(imports=[dict(row) for row in rows])

    @bp.get("/api/import/<int:batch>/rejected.csv")
    def rejection_report(batch):
        owner = db().execute("SELECT user_id FROM imports WHERE id=?", (batch,)).fetchone()
        user = current_user()
        if not owner or (user["role"] == "sales" and owner["user_id"] != user["id"]):
            raise CrmError("Import not found.", 404)
        rows = (
            db()
            .execute("SELECT * FROM import_rejections WHERE import_id=? ORDER BY row_number", (batch,))
            .fetchall()
        )
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        headers = json.loads(rows[0]["values_json"])["headers"] if rows else []
        writer.writerow(["Row", "Reason", *map(safe_cell, headers)])
        for r in rows:
            writer.writerow(
                [
                    r["row_number"],
                    safe_cell(r["reason"]),
                    *map(safe_cell, json.loads(r["values_json"])["cells"]),
                ]
            )
        return Response(
            "\ufeff" + output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="import-{batch}-rejected.csv"'},
        )
