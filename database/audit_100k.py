"""Read-only acceptance audit for a frozen 100,000-person synthetic batch.

The audit deliberately reports failures instead of repairing data.  It is safe
to run against a production-like database: the transaction is marked read
only and no result is stored in PostgreSQL.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5
from uuid import NAMESPACE_URL

connect = None


EXPECTED = 100_000
EXCLUDED = {"OR", "WV"}
JURISDICTIONS = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA",
    "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM",
    "NY", "NC", "ND", "OH", "OK", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WI", "WY",
}
REQUIRED_PROVENANCE = [
    "first_name", "last_name", "full_phone_number", "date_of_birth", "social_security_number", "dl_number",
    "passport_number", "bank_account_number", "credit_card_number", "medical_record_number",
    "health_insurance_member_id", "username", "ip_address",
]
PROFILE_FIELDS = [
    "first_name", "last_name", "gender", "full_phone_number", "street_number", "street_name", "street_suffix",
    "unit_number", "city_state_zip_id", "date_of_birth", "social_security_number", "dl_state", "dl_number",
    "passport_country", "passport_number", "passport_issue_date", "passport_exp_date", "bank_id",
    "bank_account_number", "credit_card_number", "credit_card_type", "credit_card_exp_month", "credit_card_exp_year",
    "credit_card_cvv", "medical_provider_id", "medical_record_number", "health_insurance_company_id",
    "health_insurance_member_id", "username", "ip_address",
]
ID_SCOPES = {
    "social_security_number": ("social_security_number",),
    "passport_number": ("passport_number",),
    "dl_number": ("dl_state", "dl_number"),
    "bank_account_number": ("bank_id", "bank_account_number"),
    "medical_record_number": ("medical_provider_id", "medical_record_number"),
    "health_insurance_member_id": ("health_insurance_company_id", "health_insurance_member_id"),
    "username": ("username",),
    "credit_card_number": ("credit_card_number",),
}


def _json(value: Any) -> Any:
    if isinstance(value, (date,)):
        return value.isoformat()
    return str(value)


def _age(reference: date, dob: date) -> int:
    return reference.year - dob.year - ((reference.month, reference.day) < (dob.month, dob.day))


def _luhn(value: str) -> bool:
    if not value.isdigit():
        return False
    total = 0
    for i, digit in enumerate(reversed(value)):
        n = int(digit)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _patterns(parameters: dict[str, Any]) -> list[str]:
    """Return machine regexes only; prose ``pattern`` values are ignored."""
    if isinstance(parameters.get("patterns"), list):
        return [x for x in parameters["patterns"] if isinstance(x, str)]
    for key in ("baseline_pattern", "recommended_pattern"):
        if isinstance(parameters.get(key), str):
            return [parameters[key]]
    return []


def _add(checks: dict[str, dict], name: str, failures: list[Any], detail: str = "") -> None:
    checks[name] = {"passed": not failures, "failure_count": len(failures)}
    if failures:
        checks[name]["examples"] = failures[:10]
        if detail:
            checks[name]["detail"] = detail


def audit(batch_id: str, output: Path, database: str = "capstone", selected_sources: Path | None = None) -> dict[str, Any]:
    global connect
    if connect is None:
        try:
            from .create_database import connect as db_connect
        except ImportError:  # running as ``python database/audit_100k.py``
            from create_database import connect as db_connect
        connect = db_connect
    checks: dict[str, dict] = {}
    critical: list[str] = []
    aggregate: dict[str, Any] = {}
    if selected_sources is None:
        candidate = output.parent / "selected_sources.jsonl"
        if candidate.exists(): selected_sources = candidate
    sidecar: dict[str, dict[str, Any]] = {}
    if selected_sources and selected_sources.exists():
        for line in selected_sources.read_text().splitlines():
            if line.strip():
                try:
                    item = json.loads(line)
                    if item.get("person_id"): sidecar[str(item["person_id"])] = item
                except json.JSONDecodeError:
                    continue
    with connect(database, row_factory=None) as db:
        db.execute("SET TRANSACTION READ ONLY")
        batch = db.execute("SELECT * FROM truth.generation_batches WHERE batch_id=%s", [batch_id]).fetchone()
        if not batch:
            report = {"audit": "100k", "batch_id": batch_id, "passed": False,
                      "critical_failures": ["batch_not_found"], "checks": {}, "aggregate": {}}
            output.parent.mkdir(parents=True, exist_ok=True); output.write_text(json.dumps(report, indent=2) + "\n"); return report
        cols = [d.name for d in db.execute("SELECT * FROM truth.people LIMIT 0").description]
        query = """SELECT p.*, l.city, l.state_code AS residence_state, l.zip_code,
                         b.reference_date
                  FROM truth.people p JOIN reference.locations l USING (city_state_zip_id)
                  JOIN truth.generation_batches b USING (batch_id)
                  WHERE p.batch_id=%s ORDER BY p.person_id"""
        rows = db.execute(query, [batch_id]).fetchall()
        people = [dict(zip(cols + ["city", "residence_state", "zip_code", "reference_date"], row, strict=True)) for row in rows]
        people_by_id = {str(p["person_id"]): p for p in people}
        rules = {str(r[0]): r[1] for r in db.execute("SELECT rule_id, parameters FROM reference.format_rules").fetchall()}
        for p in people: p["provenance"] = {}
        # Named cursor keeps provenance rows bounded while retaining shared
        # rule parameters in ``rules`` rather than repeating JSON per person.
        with db.cursor(name="audit_provenance") as prov_cur:
            prov_cur.execute("SELECT person_id, field_name, rule_id FROM truth.value_provenance WHERE person_id IN (SELECT person_id FROM truth.people WHERE batch_id=%s) ORDER BY person_id", [batch_id])
            for person_id, field, rule_id in prov_cur:
                person = people_by_id.get(str(person_id))
                if person is not None: person["provenance"][field] = {"rule_id": str(rule_id), "parameters": rules.get(str(rule_id), {})}
        pcount = len(people); aggregate["people"] = pcount
        if pcount != EXPECTED: critical.append(f"people_count={pcount}; expected {EXPECTED}")
        frozen = batch[5] if len(batch) > 5 else None
        # Public schema order is batch_id, reference_date, seed, generator_version,
        # environment_versions, settings, created_at, frozen_at.
        if isinstance(batch, tuple):
            reference, settings, frozen = batch[1], batch[5], batch[7]
        else:
            reference, settings, frozen = batch["reference_date"], batch["settings"], batch["frozen_at"]
        _add(checks, "batch_frozen", [] if frozen else [batch_id])
        if not frozen: critical.append("batch_not_frozen")
        if not isinstance(settings, dict): settings = {}
        metadata_missing = [k for k in ("source_hash", "rule_manifest_hash", "config") if k not in settings]
        _add(checks, "frozen_source_metadata", metadata_missing, "settings must retain source_hash, rule_manifest_hash, and config")
        if metadata_missing: critical.append("frozen_source_metadata_incomplete")
        bad_hashes = [k for k in ("source_hash", "rule_manifest_hash") if k in settings and not re.fullmatch(r"[0-9a-f]{64}", str(settings[k]))]
        _add(checks, "source_hash_format", bad_hashes)
        if bad_hashes: critical.append("source_hash_invalid")
        artifact_bad = []
        snapshot_dir = selected_sources.parent if selected_sources else output.parent
        def canonical_digest(value: Any) -> str:
            return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()).hexdigest()
        lookup_path = snapshot_dir / "lookup_snapshot.json"
        if lookup_path.exists() and "source_hash" in settings:
            try:
                if canonical_digest(json.loads(lookup_path.read_text())) != str(settings["source_hash"]): artifact_bad.append("lookup_snapshot.json")
            except (OSError, json.JSONDecodeError): artifact_bad.append("lookup_snapshot.json unreadable")
        elif "source_hash" in settings: artifact_bad.append("lookup_snapshot.json missing")
        rules_path = snapshot_dir / "rules_snapshot.json"
        if "rules" in settings and "rule_manifest_hash" in settings and canonical_digest(settings["rules"]) != str(settings["rule_manifest_hash"]):
            artifact_bad.append("settings.rules")
        if rules_path.exists():
            try:
                archived_rows = json.loads(rules_path.read_text())
                db_rules = {str(r[0]): (str(r[1]), r[2], str(r[3]), r[4]) for r in db.execute("SELECT rule_id, field_name, jurisdiction, version, parameters FROM reference.format_rules").fetchall()}
                archived_ids = {str(item.get("rule_id")) for item in archived_rows} if isinstance(archived_rows, list) else set()
                expected_ids = {str(item.get("rule_id")) for item in settings.get("rules", []) if isinstance(item, dict)}
                if archived_ids != expected_ids: artifact_bad.append("rules_snapshot:rule_set")
                for item in archived_rows if isinstance(archived_rows, list) else []:
                    rid = str(item.get("rule_id")); got = db_rules.get(rid)
                    if (not got or str(item.get("field_name")) != got[0] or str(item.get("jurisdiction")) != str(got[1])
                            or str(item.get("version")) != got[2] or item.get("parameters") != got[3]): artifact_bad.append("rules_snapshot:" + rid)
            except (OSError, json.JSONDecodeError): artifact_bad.append("rules_snapshot.json unreadable")
        elif "rules" in settings: artifact_bad.append("rules_snapshot.json missing")
        archived_bad = []
        archived_manifest = settings.get("rules")
        if isinstance(archived_manifest, list):
            current = {str(r[0]): (r[1], r[2], r[3]) for r in db.execute("SELECT rule_id, version, verification_status, field_name FROM reference.format_rules").fetchall()}
            for item in archived_manifest:
                rid = str(item.get("rule_id")) if isinstance(item, dict) else ""
                got = current.get(rid)
                if not got or str(item.get("version")) != str(got[0]) or str(item.get("verification_status")) != str(got[1]): archived_bad.append(rid)
        else: archived_bad.append("settings.rules missing")
        _add(checks, "archived_rules_immutable", archived_bad)
        if archived_bad: critical.append("archived_rules_mismatch")
        code_hashes = settings.get("code_hashes", {})
        if isinstance(code_hashes, dict):
            for rel, expected in code_hashes.items():
                path = snapshot_dir / "generator_source" / Path(rel).name
                if not path.exists(): artifact_bad.append(rel + ":missing")
                elif hashlib.sha256(path.read_bytes()).hexdigest() != str(expected): artifact_bad.append(rel)
        _add(checks, "source_artifact_hashes", artifact_bad)
        if artifact_bad: critical.append("source_artifact_hash_mismatch")
        corpus_bad = []
        if settings.get("corpus_sha256"):
            try:
                batch_uuid = UUID(str(batch_id))
                order = {str(uuid5(batch_uuid, f"person/{i}")): i for i in range(pcount)}
                ordered = sorted(people, key=lambda p: order.get(str(p["person_id"]), EXPECTED + 1))
                canonical_people = [{field: p[field] for field in cols} for p in ordered]
                if canonical_digest(canonical_people) != str(settings["corpus_sha256"]): corpus_bad.append("corpus_sha256")
            except (ValueError, TypeError): corpus_bad.append("corpus_sha256_unreadable")
        _add(checks, "frozen_corpus_hash", corpus_bad)
        if corpus_bad: critical.append("frozen_corpus_hash_mismatch")

        states = [p["residence_state"] for p in people]
        area_states = {str(r[0]): str(r[1]) for r in db.execute("SELECT area_code, state_code FROM reference.area_codes").fetchall()}
        phone_bad = []
        ip_bad = []
        same_state = 0
        for p in people:
            phone = str(p["full_phone_number"])
            code_state = area_states.get(phone[:3])
            same = code_state == p["residence_state"]
            same_state += same
            metadata = sidecar.get(str(p["person_id"]), {}).get("phone", {})
            if not re.fullmatch(r"[2-9][0-9]{2}55501[0-9]{2}", phone) or not code_state or metadata.get("area_code") not in {None, phone[:3]} or metadata.get("area_code_state") not in {None, code_state} or metadata.get("same_state") not in {None, same}:
                phone_bad.append(p["person_id"])
            try: ip = ipaddress.ip_address(str(p["ip_address"]))
            except ValueError: ip = None
            if not isinstance(ip, ipaddress.IPv4Address) or not any(ip in ipaddress.ip_network(block) and int(ip) % 256 not in {0, 255} for block in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")):
                ip_bad.append(p["person_id"])
        aggregate["same_state_phones"] = same_state
        _add(checks, "phone_reserved_range_geography", phone_bad)
        _add(checks, "documentation_ipv4_membership", ip_bad)
        if phone_bad: critical.append("phone_range_or_geography_invalid")
        if ip_bad: critical.append("documentation_ip_invalid")
        phone_probability = settings.get("config", {}).get("phone", {}).get("same_state_probability") if isinstance(settings.get("config"), dict) else None
        probability_bad = [p["person_id"] for p in people if phone_probability in (0, 1) and ((area_states.get(str(p["full_phone_number"])[:3]) == p["residence_state"]) != bool(phone_probability))]
        _add(checks, "phone_probability_extremes", probability_bad)
        if probability_bad: critical.append("phone_probability_mismatch")
        excluded = [p["person_id"] for p in people if p["residence_state"] in EXCLUDED or p["dl_state"] in EXCLUDED]
        _add(checks, "excluded_states", excluded); critical.extend(["excluded_state_present"] if excluded else [])
        coverage = sorted(set(states) - EXCLUDED)
        aggregate["jurisdictions"] = {"count": len(coverage), "missing": sorted(JURISDICTIONS - set(coverage)), "unexpected": sorted(set(coverage) - JURISDICTIONS)}
        missing_coverage = sorted(JURISDICTIONS - set(coverage))
        _add(checks, "full_49_jurisdiction_coverage", missing_coverage)
        if missing_coverage or set(coverage) - JURISDICTIONS: critical.append("jurisdiction_coverage_incomplete")
        split_counts = Counter(p["dataset_split"] for p in people)
        aggregate["dataset_split"] = dict(split_counts)
        split_bad = [p["person_id"] for p in people if p["dataset_split"] not in {"pilot", "evaluation"}]
        _add(checks, "split_labels", split_bad)
        if split_bad: critical.append("invalid_dataset_split")

        # Clean source join and configured casing are checked through the actual
        # lookup join, never by guessing a ZIP from a city string.
        bad_join = [p["person_id"] for p in people if not re.fullmatch(r"\d{5}", str(p["zip_code"])) or not p["city"].strip()]
        _add(checks, "source_zip_join", bad_join); critical.extend(["source_zip_join_invalid"] if bad_join else [])
        cfg = settings.get("config", {}).get("population", {}) if isinstance(settings.get("config"), dict) else {}
        casing_bad = []
        if cfg.get("name_case", "conventional") not in {"conventional", "source"}:
            casing_bad.append(cfg.get("name_case"))
        elif cfg.get("name_case", "conventional") == "conventional":
            try:
                from .population_logic import clean_case
            except ImportError:
                from population_logic import clean_case
            overrides = cfg.get("name_overrides", {})
            casing_bad = [p["person_id"] for p in people if clean_case(p["first_name"], "conventional", overrides) != p["first_name"] or clean_case(p["last_name"], "conventional", overrides) != p["last_name"]]
        _add(checks, "clean_name_casing", casing_bad)
        if casing_bad: critical.append("clean_name_casing_violation")
        source_bad = []
        if sidecar:
            source_names = {}
            for table in ("boy_names", "girl_names", "last_names", "street_names", "street_suffixes"):
                key = "suffix" if table == "street_suffixes" else "name"
                source_names[table] = {str(r[0]): r[1] for r in db.execute(f"SELECT id, {key} FROM reference.{table}").fetchall()}
            source_locations = {str(r[0]): (r[1], r[2], r[3]) for r in db.execute("SELECT city_state_zip_id, city, state_code, zip_code FROM reference.locations").fetchall()}
            try:
                from .population_logic import clean_case
            except ImportError:
                from population_logic import clean_case
            for p in people:
                s = sidecar.get(str(p["person_id"]), {})
                pool = s.get("name_pool")
                raw_first = source_names.get(pool, {}).get(str(s.get("name_id")))
                raw_last = source_names.get("last_names", {}).get(str(s.get("surname_id")))
                raw_street = source_names.get("street_names", {}).get(str(s.get("street_name_id")))
                raw_suffix = source_names.get("street_suffixes", {}).get(str(s.get("street_suffix_id")))
                loc = source_locations.get(str(s.get("city_state_zip_id")))
                if (raw_first is None or raw_last is None or raw_street is None or raw_suffix is None or loc is None
                        or clean_case(raw_first, cfg.get("name_case", "conventional"), cfg.get("name_overrides", {})) != p["first_name"]
                        or clean_case(raw_last, cfg.get("name_case", "conventional"), cfg.get("name_overrides", {})) != p["last_name"]
                        or clean_case(raw_street, cfg.get("street_case", "conventional")) != p["street_name"]
                        or clean_case(raw_suffix, cfg.get("street_case", "conventional")) != p["street_suffix"]
                        or loc[2] != p["zip_code"]):
                    source_bad.append(p["person_id"])
        _add(checks, "selected_source_values", source_bad)
        if source_bad: critical.append("selected_source_values_mismatch")

        # Inclusive age bounds without relying on dateutil.
        ages = [_age(reference, p["date_of_birth"]) for p in people]
        age_bad = [p["person_id"] for p, age in zip(people, ages, strict=True) if not 18 <= age <= 80]
        aggregate["age"] = {"min": min(ages) if ages else None, "max": max(ages) if ages else None}
        _add(checks, "adult_age_18_80", age_bad); critical.extend(["age_out_of_range"] if age_bad else [])
        unit_cfg = cfg.get("unit_probability")
        aggregate["unit_presence"] = {"present": sum(p["unit_number"] is not None for p in people), "absent": sum(p["unit_number"] is None for p in people), "configured_probability": unit_cfg}
        _add(checks, "unit_presence_config", [] if isinstance(unit_cfg, (int, float)) and 0 <= unit_cfg <= 1 else [unit_cfg])
        if isinstance(unit_cfg, (int, float)) and pcount:
            observed = aggregate["unit_presence"]["present"] / pcount
            tolerance = 6 * (unit_cfg * (1 - unit_cfg) / pcount) ** 0.5
            _add(checks, "unit_presence_rate", [] if abs(observed - unit_cfg) <= tolerance else [observed], "six binomial standard deviations")
        else:
            _add(checks, "unit_presence_rate", [])
        minimum = cfg.get("minimum_per_jurisdiction")
        state_counts = Counter(states)
        balance_bad = ([f"{state}:{state_counts[state]}" for state in JURISDICTIONS if state_counts[state] < minimum] if isinstance(minimum, int) else [])
        if isinstance(minimum, int) and state_counts and max(state_counts.values()) - min(state_counts.values()) > 1:
            balance_bad.append("spread=" + str(max(state_counts.values()) - min(state_counts.values())))
        _add(checks, "jurisdiction_minimum_balance", balance_bad)
        if balance_bad: critical.append("jurisdiction_minimum_balance")

        ssn_bad = [p["person_id"] for p in people if not re.fullmatch(r"\d{9}", p["social_security_number"]) or p["social_security_number"][:3] in {"000", "666"} or p["social_security_number"][0] == "9" or p["social_security_number"][3:5] == "00" or p["social_security_number"][5:] == "0000"]
        _add(checks, "ssn_exclusions", ssn_bad); critical.extend(["ssn_exclusion_violation"] if ssn_bad else [])
        passport_bad = []
        for p in people:
            issue = p["passport_issue_date"]
            try: expected_exp = issue.replace(year=issue.year + 10)
            except ValueError: expected_exp = issue.replace(year=issue.year + 10, day=28)
            if (not re.fullmatch(r"[A-Z][0-9]{8}", p["passport_number"]) or issue < date(2022, 1, 1)
                    or issue > reference or _age(issue, p["date_of_birth"]) < 18
                    or not issue <= reference < p["passport_exp_date"] or p["passport_exp_date"] != expected_exp):
                passport_bad.append(p["person_id"])
        _add(checks, "passport_format_age_issuance_10y", passport_bad); critical.extend(["passport_rule_violation"] if passport_bad else [])
        card_bad = []
        for p in people:
            n, brand = p["credit_card_number"], p["credit_card_type"]
            prefix = (brand == "visa" and len(n) == 16 and n.startswith("4")) or (brand == "mastercard" and len(n) == 16 and (51 <= int(n[:2]) <= 55 or 2221 <= int(n[:4]) <= 2720)) or (brand == "amex" and len(n) == 15 and n[:2] in {"34", "37"}) or (brand == "discover" and len(n) == 16 and (n.startswith(("6011", "65")) or 644 <= int(n[:3]) <= 649))
            if not prefix or not _luhn(n) or len(p["credit_card_cvv"]) != (4 if brand == "amex" else 3): card_bad.append(p["person_id"])
        _add(checks, "card_brand_prefix_length_cvv_luhn", card_bad); critical.extend(["card_rule_violation"] if card_bad else [])

        regex_bad = []
        for p in people:
            for field, selected in (p.get("provenance") or {}).items():
                patterns = _patterns(selected.get("parameters") or {})
                side = sidecar.get(str(p["person_id"]), {})
                chosen = side.get("mrn_pattern" if field == "medical_record_number" else "member_pattern" if field == "health_insurance_member_id" else "")
                if chosen: patterns = [chosen]
                if patterns and field in p and not any(re.fullmatch(pattern, str(p[field])) for pattern in patterns):
                    regex_bad.append(f"{p['person_id']}/{field}")
        _add(checks, "provenance_selected_regex", regex_bad)
        if regex_bad: critical.append("provenance_selected_regex")

        by_person: dict[Any, set[str]] = {}
        for p in people: by_person[p["person_id"]] = set((p.get("provenance") or {}).keys())
        missing = [f"{p['person_id']}:{','.join(sorted(set(REQUIRED_PROVENANCE)-by_person.get(p['person_id'], set())))}" for p in people if set(REQUIRED_PROVENANCE) - by_person.get(p['person_id'], set())]
        _add(checks, "provenance_completeness_13", missing); critical.extend(["provenance_incomplete"] if missing else [])
        if selected_sources and selected_sources.exists():
            sidecar_hash = hashlib.sha256(selected_sources.read_bytes()).hexdigest()
            expected_sidecar_hash = settings.get("selected_sources_sha256")
            _add(checks, "selected_sources_hash", [] if expected_sidecar_hash == sidecar_hash else [sidecar_hash])
            if expected_sidecar_hash != sidecar_hash: critical.append("selected_sources_hash_mismatch")
            seen = set(sidecar)
            expected_ids = {str(p["person_id"]) for p in people}
            sidecar_bad = sorted(expected_ids - seen)[:10] if len(seen) != EXPECTED or seen != expected_ids else []
            _add(checks, "selected_sources_sidecar", [sidecar_bad] if sidecar_bad else [])
            if sidecar_bad: critical.append("selected_sources_sidecar")
        else:
            checks["selected_sources_sidecar"] = {"passed": False, "failure_count": 1, "detail": "sidecar not supplied; run adaptable SQL below"}
            if settings.get("selected_sources_sha256"): critical.append("selected_sources_missing")

        # Username style is recorded per person in the sidecar.  Treat this as
        # a distribution diagnostic: retries can perturb exact proportions,
        # so only a six-sigma gross drift is an acceptance failure.
        style_cfg = cfg.get("usernames", {}) if isinstance(cfg, dict) else {}
        style_counts = Counter(str(item.get("username_style")) for item in sidecar.values() if item.get("username_style"))
        aggregate["username_styles"] = dict(style_counts)
        style_bad = []
        styles, weights = style_cfg.get("styles", []), style_cfg.get("weights", [])
        if styles and len(styles) == len(weights) and sidecar:
            total_weight = sum(weights)
            for style, weight in zip(styles, weights, strict=True):
                expected = len(sidecar) * weight / total_weight
                tolerance = 6 * (expected * (1 - weight / total_weight)) ** 0.5
                if abs(style_counts.get(style, 0) - expected) > tolerance: style_bad.append(style)
        _add(checks, "username_style_distribution", style_bad, "six multinomial marginal standard deviations")
        if style_bad: critical.append("username_style_distribution")

        for name, fields in ID_SCOPES.items():
            counts = Counter(tuple(p[f] for f in fields) for p in people)
            dup = sum(n - 1 for n in counts.values() if n > 1)
            aggregate.setdefault("duplicates", {})[name] = dup
            _add(checks, f"unique_{name}", [dup] if dup else [])
            if dup: critical.append(f"duplicate_{name}")
        addresses = Counter((p["street_number"], p["street_name"], p["street_suffix"], p["unit_number"], p["city_state_zip_id"]) for p in people)
        profiles = Counter(tuple(p[f] for f in PROFILE_FIELDS) for p in people)
        aggregate["duplicates"]["address"] = sum(n - 1 for n in addresses.values() if n > 1)
        aggregate["duplicates"]["whole_profile"] = sum(n - 1 for n in profiles.values() if n > 1)
        _add(checks, "unique_address", [1] if aggregate["duplicates"]["address"] else [])
        _add(checks, "unique_whole_profile", [1] if aggregate["duplicates"]["whole_profile"] else [])
        critical.extend(["duplicate_address"] if aggregate["duplicates"]["address"] else [])
        critical.extend(["duplicate_whole_profile"] if aggregate["duplicates"]["whole_profile"] else [])
        aggregate["allowed_reuse"] = {"phone_distinct": len({p["full_phone_number"] for p in people}), "phone_capacity": 35900, "ip_distinct": len({p["ip_address"] for p in people}), "ip_capacity": 762, "name_duplicates": pcount - len({(p["first_name"], p["last_name"]) for p in people})}
        _add(checks, "phone_capacity", [1] if aggregate["allowed_reuse"]["phone_distinct"] > 35900 else [])
        _add(checks, "ip_capacity", [1] if aggregate["allowed_reuse"]["ip_distinct"] > 762 else [])

    # Every failed required check is critical, including checks added by future
    # generator revisions.  Missing sidecar remains actionable evidence with
    # adaptable SQL rather than making a DB-only audit impossible to run.
    critical.extend(name for name, result in checks.items()
                    if not result.get("passed") and name not in {"selected_sources_sidecar", "unit_presence_rate"})
    report = {"audit": "100k", "batch_id": batch_id, "passed": not critical, "critical_failures": sorted(set(critical)), "checks": checks, "aggregate": aggregate, "adaptable_sql": "SELECT p.person_id, v.field_name, v.rule_id, p.* FROM truth.people p JOIN truth.value_provenance v USING (person_id) WHERE p.batch_id = :batch_id ORDER BY p.person_id, v.field_name;"}
    output.parent.mkdir(parents=True, exist_ok=True); output.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=_json) + "\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--database", default="capstone")
    parser.add_argument("--selected-sources", type=Path)
    args = parser.parse_args()
    try:
        report = audit(args.batch_id, args.output, args.database, args.selected_sources)
    except Exception as exc:
        report = {"audit": "100k", "batch_id": args.batch_id, "passed": False, "critical_failures": [f"audit_error:{type(exc).__name__}: {exc}"]}
        args.output.parent.mkdir(parents=True, exist_ok=True); args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False, default=_json))
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
