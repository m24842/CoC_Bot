"""Best-effort observations of stored Builder resources; no game input."""

import hashlib
import json
import math
import re
import time
from datetime import datetime, timezone


ROIS = {
    "gold": (.80, .036, .955, .070),
    "elixir": (.80, .105, .955, .140),
    "gems": (.872, .175, .955, .205),
}


def _crop(frame, bounds):
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = bounds
    return frame[int(y1 * height):int(y2 * height), int(x1 * width):int(x2 * width)]


def read_builder_hud(frame, reader, gold_template):
    import cv2
    import numpy as np

    if frame.shape != (1080, 1920, 3):
        raise ValueError("Unsupported Builder HUD dimensions")
    hud = cv2.cvtColor(_crop(frame, (.5, 0, 1, .13)), cv2.COLOR_RGB2GRAY)
    template = cv2.cvtColor(gold_template, cv2.COLOR_RGB2GRAY) if gold_template.ndim == 3 else gold_template
    identity = float(cv2.minMaxLoc(cv2.matchTemplate(hud, template, cv2.TM_CCOEFF_NORMED))[1])
    button = _crop(frame, (.89, .84, .98, .96)).astype(np.int16)
    yellow = (button[..., 0] > 140) & (button[..., 1] > 100) & (button[..., 2] < 120)
    if not math.isfinite(identity) or identity < .94 or yellow.mean() < .20:
        raise ValueError("Own Builder village HUD was not verified")

    balances, confidence = {}, {}
    for resource, bounds in ROIS.items():
        region = _crop(frame, bounds).astype(np.int16)
        white = ((region.min(axis=2) >= 220) & (region.max(axis=2) - region.min(axis=2) < 35)).astype(np.uint8)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(white, 8)
        keep = [index for index in range(1, count)
                if 16 <= stats[index, cv2.CC_STAT_HEIGHT] <= 35
                and 3 <= stats[index, cv2.CC_STAT_WIDTH] <= 35
                and stats[index, cv2.CC_STAT_AREA] >= 30]
        mask = np.isin(labels, keep).astype(np.uint8) * 255
        ys, xs = np.where(mask != 0)
        if not len(xs):
            raise ValueError(f"No {resource} number glyphs")
        occupied = (mask != 0).any(axis=0)
        digit_count = int(np.count_nonzero(occupied & ~np.r_[False, occupied[:-1]]))
        if not 1 <= digit_count <= 9:
            raise ValueError(f"Ambiguous {resource} glyph count")
        number = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        readings = []
        # A second scale can confirm a complete number when padding changes
        # OCR confidence. Reject disagreements even on the weaker reading.
        for padding, scale in ((6, 2), (9, 2), (6, 3)):
            canvas = cv2.copyMakeBorder(number, padding, padding, padding, padding, cv2.BORDER_CONSTANT, value=0)
            canvas = cv2.resize(canvas, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
            result = reader.recognize(canvas, horizontal_list=[[0, canvas.shape[1], 0, canvas.shape[0]]],
                                      free_list=[], allowlist="0123456789", detail=1)
            if len(result) != 1:
                raise ValueError(f"Ambiguous {resource} OCR result")
            _, text, certainty = result[0]
            certainty = float(certainty)
            if not re.fullmatch(r"[0-9]+", text) or len(text) != digit_count or not math.isfinite(certainty):
                raise ValueError(f"Uncertain or incomplete {resource} digits")
            amount = int(text)
            if readings and amount != readings[0][0]:
                raise ValueError(f"Disagreeing {resource} OCR variants")
            readings.append((amount, certainty))
            verified = [score for _, score in readings if score >= .90]
            if len(verified) == 2:
                break
        if len(verified) < 2:
            raise ValueError(f"Uncertain or incomplete {resource} digits")
        balances[resource] = readings[0][0]
        confidence[resource] = min(verified)

    gold = _crop(frame, (.79, .045, .81, .065)).astype(np.int16)
    elixir = _crop(frame, (.79, .113, .81, .133)).astype(np.int16)
    gold_fill = ((gold[..., 0] > 140) & (gold[..., 1] > 90) & (gold[..., 2] < 100)
                 & (gold[..., 0] > gold[..., 2] + 60) & (gold[..., 1] > gold[..., 2] + 50))
    elixir_fill = ((elixir[..., 0] > 95) & (elixir[..., 2] > 130) & (elixir[..., 1] < 105)
                   & (elixir[..., 2] > elixir[..., 1] + 65) & (elixir[..., 0] > elixir[..., 1] + 40))
    return {"balances": balances, "confidence": confidence, "builder_hud_confidence": identity,
            "cap_suspected": {"gold": bool(gold_fill.mean() >= .5), "elixir": bool(elixir_fill.mean() >= .5)}}


def credit_record(kind, before, after, cart_evidence=None):
    record = {"time_utc": datetime.now(timezone.utc).isoformat(), "kind": kind,
              "verified": False, "net_gold_credit": None, "stored_elixir_delta": None,
              "before": before, "after": after,
              "note": "Stored balance changes only; gross battle rewards, bonuses and uncollected defense earnings are not measured."}
    if kind == "cart_collection_credit":
        record["cart_evidence"] = cart_evidence
    if not before or not after or not before.get("verified") or not after.get("verified"):
        record["reason"] = "missing_or_unverified_balance_snapshot"
        return record
    if any(snapshot.get("cap_suspected", {}).get(resource, False) for snapshot in (before, after) for resource in ("gold", "elixir")):
        record["reason"] = "storage_cap_suspected"
        return record
    start, end = before["balances"], after["balances"]
    if start["gems"] != end["gems"]:
        record["reason"] = "gem_balance_changed"
        return record
    gold, elixir = end["gold"] - start["gold"], end["elixir"] - start["elixir"]
    if gold < 0 or elixir < 0:
        record["reason"] = "negative_balance_change"
        return record
    if kind == "cart_collection_credit" and not (cart_evidence and cart_evidence.get("verified") and cart_evidence.get("collect_clicked")):
        record["reason"] = "elixir_cart_and_collection_not_verified"
        return record
    record.update(verified=True, net_gold_credit=gold, stored_elixir_delta=elixir, gems_unchanged=True)
    return record


def _local_reader(ocr_handler, frame):
    if not hasattr(ocr_handler, "reader"):
        ocr_handler.local_ocr(_crop(frame, ROIS["gold"]))
    reader = getattr(ocr_handler, "reader", None)
    if reader is None:
        raise ValueError("Local OCR confidence interface unavailable")
    return reader


def runtime_snapshot(label):
    from utils import Frame_Handler, OCR_Handler, Asset_Manager, logger

    previous, frame = None, None
    result = {"verified": False, "label": label, "time_utc": datetime.now(timezone.utc).isoformat()}
    try:
        for _ in range(3):
            frame = Frame_Handler.get_frame(grayscale=False)
            try:
                reading = read_builder_hud(frame, _local_reader(OCR_Handler, frame), Asset_Manager.upgrader_assets["builder_gold"])
                if previous and reading["balances"] == previous["balances"] and reading["cap_suspected"] == previous["cap_suspected"]:
                    result.update(reading, verified=True, stable_reads=2)
                    break
                previous = reading
            except Exception as error:
                previous = None
                result["reason"] = str(error)
            time.sleep(.25)
        if not result["verified"]:
            result.setdefault("reason", "balance_reads_not_stable")
            logger.warning(f"Builder loot {label}: unverified ({result['reason']})")
    except Exception as error:
        result["reason"] = str(error)
        logger.warning(f"Builder loot {label}: observation failed ({error})")
    finally:
        if frame is not None:
            try:
                filename = f"builder_loot_{label}.png"
                Frame_Handler.save_frame(frame, filename)
                result.update(frame_filename=filename, frame_rgb_sha256=hashlib.sha256(frame.tobytes()).hexdigest())
            except Exception:
                pass
    return result


def runtime_cart_evidence(collect_matched):
    from utils import OCR_Handler, Frame_Handler

    result = {"verified": False, "collect_matched": bool(collect_matched), "collect_clicked": False}
    try:
        frame = Frame_Handler.get_frame(grayscale=False)
        reader = _local_reader(OCR_Handler, frame)
        words = reader.readtext(_crop(frame, (.15, .06, .85, .26)), detail=1)
        matches = [(text, float(confidence)) for _, text, confidence in words
                   if re.sub(r"[^a-z]", "", text.lower()) == "elixircart"
                   and math.isfinite(float(confidence)) and float(confidence) >= .90]
        result.update(verified=bool(matches and collect_matched), title_matches=matches)
        Frame_Handler.save_frame(frame, "builder_loot_cart_prompt.png")
    except Exception as error:
        result["reason"] = str(error)
    return result


def runtime_credit_record(kind, before, after, cart_evidence=None):
    try:
        from utils import DEBUG_DIR, INSTANCE_ID, logger
        record = credit_record(kind, before, after, cart_evidence)
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{INSTANCE_ID}_builder_loot" if INSTANCE_ID else "builder_loot"
        line = json.dumps(record, allow_nan=False)
        with (DEBUG_DIR / f"{name}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        (DEBUG_DIR / f"{name}_latest.json").write_text(line + "\n", encoding="utf-8")
        if record["verified"]:
            logger.info(f"Builder {kind}: net stored Gold +{record['net_gold_credit']}; stored Elixir +{record['stored_elixir_delta']}; gems unchanged; uncollected defense earnings not measured")
        else:
            logger.warning(f"Builder {kind}: unverified ({record['reason']}); no zero-credit claim")
        from activity_status import report_activity
        from recovery import active_village_name

        account = active_village_name()
        if account:
            label = "Builder raid" if kind == "builder_attack_credit" else "Builder cart collection"
            observed = {"verified": record["verified"], "kind": label, "village": "Builder"}
            if record["verified"]:
                observed.update(gold=record["net_gold_credit"], elixir=record["stored_elixir_delta"],
                                event_id=f"{kind}:{record['time_utc']}")
            report_activity(account=account, loot=observed)
        return record
    except Exception:
        return None
