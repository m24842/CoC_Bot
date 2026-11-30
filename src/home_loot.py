"""Local observations of net stored Home resources; never send game input.

Gross battle rewards and passive resource gains cannot be separated here.
Missing OCR confidence, account verification, or storage headroom stays unknown.
"""

from datetime import datetime, timezone
import math
import os
import re
import time
from uuid import uuid4

import cv2
import numpy as np

from home_resources import _verify_home_hud, read_home_resource_state


# Calibrated against the retained rendered Home HUD in single-upgrade-result.png:
# Gold 8 113 600, Elixir 6 304 071, Dark Elixir 198 198, Gems 1 244.
ROIS = {"gold": (.80, .036, .955, .070), "elixir": (.80, .105, .955, .140),
        "dark_elixir": (.85, .175, .955, .210), "gems": (.872, .245, .955, .280)}
RESOURCES = ("gold", "elixir", "dark_elixir")


def _number(frame, bounds, reader):
    x1, y1, x2, y2 = bounds
    region = frame[int(y1 * 1080):int(y2 * 1080), int(x1 * 1920):int(x2 * 1920)].astype(np.int16)
    white = ((region.min(2) >= 220) & (region.max(2) - region.min(2) < 35)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(white, 8)
    keep = [i for i in range(1, count) if 16 <= stats[i, cv2.CC_STAT_HEIGHT] <= 35
            and 3 <= stats[i, cv2.CC_STAT_WIDTH] <= 35 and stats[i, cv2.CC_STAT_AREA] >= 30]
    mask = np.isin(labels, keep).astype(np.uint8) * 255
    ys, xs = np.where(mask != 0)
    if not len(xs):
        raise ValueError("missing_number_glyphs")
    occupied = (mask != 0).any(axis=0)
    digits = int(np.count_nonzero(occupied & ~np.r_[False, occupied[:-1]]))
    if not 1 <= digits <= 9:
        raise ValueError("ambiguous_number_glyphs")
    number = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    amount, accepted = None, []
    for padding, scale in ((6, 2), (9, 2), (6, 3)):
        canvas = cv2.copyMakeBorder(number, padding, padding, padding, padding, cv2.BORDER_CONSTANT, value=0)
        canvas = cv2.resize(canvas, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        result = reader.recognize(canvas, horizontal_list=[[0, canvas.shape[1], 0, canvas.shape[0]]],
                                  free_list=[], allowlist="0123456789", detail=1)
        if len(result) != 1:
            raise ValueError("ambiguous_number_ocr")
        _, text, confidence = result[0]
        confidence = float(confidence)
        if (not isinstance(text, str) or not re.fullmatch(r"[0-9]+", text) or len(text) != digits
                or not math.isfinite(confidence) or not 0 <= confidence <= 1):
            raise ValueError("incomplete_number_ocr")
        value = int(text)
        if amount is not None and amount != value:
            raise ValueError("disagreeing_number_ocr")
        amount = value
        if confidence >= .90:
            accepted.append(confidence)
        if len(accepted) == 2:
            return amount, min(accepted)
    raise ValueError("low_confidence_number_ocr")


def read_home_hud(frame, reader, gold_template):
    """Read four balances only after normal Home HUD and coin verification."""
    _verify_home_hud(frame)
    if not callable(getattr(reader, "recognize", None)):
        raise ValueError("local_confidence_reader_unavailable")
    template = gold_template[8:-8, 8:-8]
    hud = cv2.cvtColor(frame[:140, 960:], cv2.COLOR_RGB2GRAY)
    pattern = cv2.cvtColor(template, cv2.COLOR_RGB2GRAY)
    score = float(cv2.minMaxLoc(cv2.matchTemplate(hud, pattern, cv2.TM_CCOEFF_NORMED))[1])
    if not math.isfinite(score) or score < .94:
        raise ValueError("home_currency_not_verified")
    balances, confidence = {}, {}
    for resource, bounds in ROIS.items():
        balances[resource], confidence[resource] = _number(frame, bounds, reader)
    return {"balances": balances, "confidence": confidence, "home_hud_confidence": score,
            "cap_suspected": read_home_resource_state(frame)}


def _active_identity():
    import recovery

    profile = recovery._active_village.get()
    if profile is None or not profile.name.strip() or recovery.active_village_name() != profile.name:
        raise ValueError("named_account_context_unavailable")
    return profile.name, f"{os.getpid()}:{id(profile)}"


def runtime_snapshot(label):
    """Capture at most three frames; use an existing local reader only."""
    from utils import Asset_Manager, Frame_Handler, OCR_Handler, logger
    import recovery

    result = {"verified": False, "label": label, "time_utc": datetime.now(timezone.utc).isoformat(),
              "observation_id": uuid4().hex}
    try:
        account, context = _active_identity()
        result.update(account=account, context_id=context)
        # Never call get_text/local_ocr: either may initialize models or contact
        # external services. Telemetry cannot trigger either behavior.
        reader = getattr(OCR_Handler, "reader", None)
        if not callable(getattr(reader, "recognize", None)):
            raise ValueError("local_confidence_reader_unavailable")
        previous = None
        for attempt in range(3):
            frame = Frame_Handler.get_frame(grayscale=False)
            if _active_identity() != (account, context):
                raise ValueError("account_context_changed")
            if not recovery.verify_village(frame, expected_name=account):
                raise ValueError("village_identity_not_verified")
            reading = read_home_hud(frame, reader, Asset_Manager.upgrader_assets["home_gold"])
            if previous and all(reading[key] == previous[key] for key in ("balances", "cap_suspected")):
                result.update(reading, verified=True, identity_verified=True, stable_reads=2)
                return result
            previous = reading
            if attempt < 2:
                time.sleep(.25)
        result["reason"] = "balance_reads_not_stable"
    except Exception as error:
        result["reason"] = str(error) if isinstance(error, ValueError) else "balance_observation_unavailable"
    logger.debug(f"Home loot {label}: unverified ({result.get('reason', 'unknown')})")
    return result


def credit_record(before, after):
    """Measure net stored changes only when both snapshots prove the same pass."""
    record = {"verified": False, "kind": "Home raid", "village": "Home",
              "note": "Net stored balance changes; gross raid rewards and passive income are not separated."}
    try:
        for snapshot in (before, after):
            if (not isinstance(snapshot, dict) or snapshot.get("verified") is not True
                    or snapshot.get("identity_verified") is not True or snapshot.get("stable_reads") != 2
                    or not snapshot.get("account") or not snapshot.get("context_id")
                    or not snapshot.get("observation_id")):
                raise ValueError("missing_or_unverified_balance_snapshot")
            balances, confidence = snapshot["balances"], snapshot["confidence"]
            hud_confidence = float(snapshot["home_hud_confidence"])
            if not math.isfinite(hud_confidence) or not .94 <= hud_confidence <= 1:
                raise ValueError("unverified_home_currency_identity")
            if set(balances) != set(ROIS) or set(confidence) != set(ROIS):
                raise ValueError("incomplete_balance_snapshot")
            if any(type(balances[r]) is not int or not 0 <= balances[r] < 10 ** 9 for r in ROIS):
                raise ValueError("invalid_resource_balance")
            if any(not math.isfinite(float(confidence[r])) or not .90 <= float(confidence[r]) <= 1 for r in ROIS):
                raise ValueError("unverified_balance_confidence")
            caps = snapshot["cap_suspected"]
            if set(caps) != set(RESOURCES) or any(type(caps[r]) is not bool for r in RESOURCES):
                raise ValueError("unverified_storage_headroom")
            if any(caps.values()):
                raise ValueError("storage_cap_suspected")
        if (before["account"], before["context_id"]) != (after["account"], after["context_id"]):
            raise ValueError("account_context_changed")
        if before["balances"]["gems"] != after["balances"]["gems"]:
            raise ValueError("gem_balance_changed")
        deltas = {r: after["balances"][r] - before["balances"][r] for r in RESOURCES}
        if any(value < 0 for value in deltas.values()):
            raise ValueError("negative_balance_change")
        record.update(verified=True, account=after["account"], context_id=after["context_id"], **deltas,
                      event_id=f"Home raid:{before['observation_id']}:{after['observation_id']}")
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        record["reason"] = str(error) if isinstance(error, ValueError) else "invalid_balance_snapshot"
    return record


def runtime_credit_record(before, after):
    """Publish verified numeric gains or an explicit unknown observation locally."""
    record = credit_record(before, after)
    try:
        from activity_status import report_activity

        account, context = _active_identity()
        if record["verified"] and (record["account"], record["context_id"]) != (account, context):
            record = {"verified": False, "kind": "Home raid", "village": "Home",
                      "reason": "active_account_context_changed"}
        observed = {"verified": record["verified"], "kind": "Home raid", "village": "Home"}
        if record["verified"]:
            observed.update({key: record[key] for key in (*RESOURCES, "event_id")})
        report_activity(account=account, loot=observed)
    except Exception:
        pass
    return record
