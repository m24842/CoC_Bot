from utils import *
from builder_loot import runtime_snapshot, runtime_cart_evidence, runtime_credit_record
from game_popups import dismiss_blocked_hero_panel
try:
    import configs
    from configs import *
except:
    import configs_build as configs
    from configs_build import *

class Upgrader:
    def __init__(self):
        self.assets = Asset_Manager.upgrader_assets
        self.misc_assets = Asset_Manager.misc_assets
        self.slot_observations = {}

    def _observe_slot(self, key, value):
        if not hasattr(self, "slot_observations"):
            self.slot_observations = {}
        self.slot_observations[key] = value
        return value

    @staticmethod
    def _report_confirmed_upgrade(name, village):
        try:
            from activity_status import report_activity
            from recovery import active_village_name

            report_activity(account=active_village_name(),
                            upgrade={"name": name, "village": village, "verified": True})
        except Exception:
            logger.exception("Could not publish the confirmed upgrade")

    # ============================================================
    # 📱 Screen Interaction
    # ============================================================
    
    def _click_build_button(self):
        Input_Handler.click(0.95, -0.05)
    
    def _click_home_builders(self):
        Input_Handler.click(0.77, -0.05)
    
    def _click_home_lab(self):
        Input_Handler.click(0.84, -0.05)
    
    def _click_pet_house(self):
        Input_Handler.click(0.97, -0.05)

    def _click_builder_builders(self):
        Input_Handler.click(0.8, -0.05)
    
    def _click_builder_lab(self):
        Input_Handler.click(0.94, -0.05)

    def _builder_upgrade_menu_visible(self, frame):
        import cv2

        close_area = Frame_Handler.crop(frame, 0.967, 0.005, 0.998, 0.060)
        red = cv2.inRange(close_area, (170, 0, 0), (255, 100, 100))
        if cv2.countNonZero(red) < red.size * 0.1:
            return False
        for name, bounds in (
            ("builder_upgrade_building_tab", (0.77, 0.89, 0.83, 0.96)),
            ("builder_upgrade_research_tab", (0.90, 0.89, 0.96, 0.96)),
        ):
            icon = self.misc_assets.get(name)
            if icon is None:
                return False
            area = Frame_Handler.crop(frame, *bounds)
            if Frame_Handler.locate(icon, area, thresh=0.92) == (None, None):
                return False
        return True

    def _open_builder_upgrade_list(self, click_tab):
        import time

        if not in_builder_base():
            return False
        self._click_build_button()
        time.sleep(0.5)
        frame = Frame_Handler.get_frame(grayscale=False)
        if not self._builder_upgrade_menu_visible(frame):
            self._save_upgrade_diagnostic(frame, "builder_upgrade_menu_not_open.png")
            return False
        click_tab()
        time.sleep(0.5)
        return True

    def _click_upgrade(self, timeout=5):
        import cv2, numpy as np
        scale_templates = []
        for scale in np.arange(0.9, 1.1, 0.1):
            scale_templates.append(cv2.resize(self.assets["upgrade"], (0, 0), fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST))
        
        def locate():
            xys = Frame_Handler.batch_locate(scale_templates, thresh=0.90, grayscale=False)
            for x, y in xys:
                if x is None or y is None: continue
                return x, y
            return None, None

        return click_with_timeout(locate, timeout=timeout)

    def _click_home_confirm(self, timeout=5, *, upgrade_name=None,
                            currencies=("gold", "elixir", "dark_elixir")):
        return click_with_timeout(
            lambda: self._payment_confirm_location(
                Frame_Handler.get_frame(grayscale=False), upgrade_name, currencies),
            timeout=timeout
        )

    @staticmethod
    def _confident_upgrade_name(names, matches):
        import math

        if not names or len(names) != len(matches):
            raise ValueError("No complete upgrade-name comparison")
        candidates = []
        for name, (x, y, confidence) in zip(names, matches):
            confidence = float(confidence)
            if not math.isfinite(confidence):
                raise ValueError("Non-finite upgrade-name confidence")
            located = (x is not None and y is not None
                       and math.isfinite(float(x)) and math.isfinite(float(y)))
            candidates.append((confidence if located else -1, name))
        candidates.sort(reverse=True)
        confidence, name = candidates[0]
        if confidence < .85 or (len(candidates) > 1 and confidence - candidates[1][0] < .08):
            raise ValueError("Upgrade name is weak or ambiguous")
        return name.casefold()

    def _recognize_upgrade_name(self, frame, categories):
        x, y = Frame_Handler.locate(self.assets["upgrade_name"], frame=frame, ref="lc", thresh=.9)
        if x is None or y is None or not (.05 <= x <= .9 and .01 <= y <= .25):
            raise ValueError("Upgrade dialog title was not verified")
        section = Frame_Handler.crop(frame, x + .122, max(0, y - .04), 1 - x, y + .035)
        if section.size == 0:
            raise ValueError("Upgrade title has invalid geometry")
        section = Frame_Handler.high_contrast(section, thresh=200)
        # Repeated vocabulary entries are one identity, not competing names.
        distinct = {}
        for name in get_vocab_in_categories(categories):
            if isinstance(name, str) and name.strip():
                distinct.setdefault(name.casefold(), name)
        names = list(distinct.values())
        templates = self._get_upgrade_templates(names, include_new=False, font_size=35)
        matches = Frame_Handler.batch_locate(templates, section, thresh=0, grayscale=True,
                                             return_confidence=True)
        return self._confident_upgrade_name(names, matches)

    @staticmethod
    def _confirmation_price(region):
        """Read one complete white price line using local digit shapes only."""
        import cv2, numpy as np

        if region.size == 0 or Upgrader._wall_price_is_red(region):
            return None
        white = cv2.inRange(region, (220, 220, 220), (255, 255, 255))
        count, _, stats, _ = cv2.connectedComponentsWithStats(white, 8)
        components = [tuple(map(int, stats[index])) for index in range(1, count)
                      if stats[index, cv2.CC_STAT_HEIGHT] >= 10
                      and stats[index, cv2.CC_STAT_AREA] >= 20]
        components.sort()
        if not 1 <= len(components) <= 9:
            return None
        tops = [top for left, top, width, height, area in components]
        heights = [height for left, top, width, height, area in components]
        if max(tops) - min(tops) > 5 or max(heights) - min(heights) > 5:
            return None
        values = []
        for index, (left, top, width, height, area) in enumerate(components):
            if width > 2 * height or height > 40:
                return None
            if index and left - (components[index - 1][0] + components[index - 1][2]) > height * 1.5:
                return None
            glyph = white[top:top + height, left:left + width]
            scores = []
            for digit in range(10):
                best = 0
                for size in range(20, 36):
                    template = Frame_Handler.grayscale(render_text(str(digit), "SupercellMagic", size))
                    template = cv2.inRange(template, 220, 255)
                    ys, xs = np.where(template)
                    if not len(xs):
                        continue
                    template = template[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                    if abs(template.shape[1] / template.shape[0] - width / height) > .15:
                        continue
                    template = cv2.resize(template, (width, height), interpolation=cv2.INTER_NEAREST)
                    score = float(cv2.matchTemplate(glyph, template, cv2.TM_CCOEFF_NORMED)[0, 0])
                    if np.isfinite(score):
                        best = max(best, score)
                scores.append((best, str(digit)))
            scores.sort(reverse=True)
            if scores[0][0] < .80 or scores[0][0] - scores[1][0] < .10:
                return None
            values.append(scores[0][1])
        if len(values) > 1 and values[0] == "0":
            return None
        amount = int("".join(values))
        return amount if amount > 0 else None

    def _payment_currency_present(self, region, currency):
        import cv2, numpy as np

        names = {"gold": "home_gold", "builder_gold": "builder_gold",
                 "elixir": "currency_elixir", "builder_elixir": "currency_builder_elixir",
                 "dark_elixir": "currency_dark_elixir", "gems": "currency_gems"}
        template = self.assets.get(names.get(currency, ""))
        if template is None or region.size == 0:
            return False

        def mask(image):
            hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)
            if currency in ("gold", "builder_gold"):
                return cv2.inRange(hsv, (15, 120, 120), (42, 255, 255))
            if currency in ("elixir", "builder_elixir"):
                return cv2.inRange(hsv, (130, 100, 100), (175, 255, 255))
            if currency == "gems":
                return cv2.inRange(hsv, (35, 70, 80), (90, 255, 255))
            return cv2.inRange(hsv, (100, 20, 20), (179, 255, 180))

        observed_mask = mask(region)
        for scale in np.arange(.35, 1.21, .025):
            icon = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
            if icon.shape[0] > region.shape[0] or icon.shape[1] > region.shape[1]:
                continue
            silhouette = mask(icon)
            if cv2.countNonZero(silhouette) < 20:
                continue
            color = cv2.matchTemplate(region, icon, cv2.TM_CCORR_NORMED, mask=silhouette)
            shape = cv2.matchTemplate(observed_mask, silhouette, cv2.TM_CCOEFF_NORMED)
            if np.any((np.nan_to_num(color, nan=0, posinf=0, neginf=0) >= .985)
                      & (np.nan_to_num(shape, nan=0, posinf=0, neginf=0) >= .75)):
                return True
        return False

    def _payment_confirm_location(self, frame, upgrade_name, currencies):
        import cv2, numpy as np

        allowed = set(currencies)
        normal = {"gold", "elixir", "dark_elixir", "builder_gold", "builder_elixir"}
        if not isinstance(upgrade_name, str) or not upgrade_name.strip() or not allowed or not allowed <= normal:
            return None, None
        if not isinstance(frame, np.ndarray) or frame.shape != (1080, 1920, 3) or frame.dtype != np.uint8:
            return None, None
        try:
            if self._recognize_upgrade_name(frame, ["all"]) != upgrade_name.casefold():
                return None, None
        except (ValueError, KeyError):
            return None, None
        valid = []
        for x, y, width, height in self._wall_label_matches(frame, self.assets["confirm"], .90):
            if not (.15 <= x / 1920 <= .85 and .65 <= y / 1080 <= .92):
                continue
            left, right = max(0, int(x - .60 * width)), min(1920, int(x + .60 * width))
            top, bottom = max(0, int(y - .5 * height)), min(1080, int(y + 2.3 * height))
            button = frame[top:bottom, left:right]
            green = cv2.inRange(button, (150, 190, 0), (235, 255, 190))
            if cv2.countNonZero(green) < green.size * .20:
                continue
            price = frame[int(y + .65 * height):int(y + 1.85 * height), left:int(x + .25 * width)]
            icon = frame[int(y + .4 * height):bottom, int(x + .25 * width):right]
            amount = self._confirmation_price(price)
            if amount is None or self._payment_currency_present(button, "gems"):
                continue
            observed = [currency for currency in normal if self._payment_currency_present(icon, currency)]
            if len(observed) == 1 and observed[0] in allowed:
                valid.append((x / 1920, y / 1080))
        return valid[0] if len(valid) == 1 else (None, None)

    @staticmethod
    def _wall_price_is_red(region):
        import cv2, numpy as np

        if region.size == 0: return True
        hsv = cv2.cvtColor(region, cv2.COLOR_RGB2HSV)
        red = (((hsv[:, :, 0] <= 8) | (hsv[:, :, 0] >= 172))
               & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 150))
        return np.count_nonzero(red) >= 3

    def _wall_has_gold_icon(self, region):
        import cv2, numpy as np

        if region.size == 0: return False
        def gold_mask(image):
            hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)
            return cv2.inRange(hsv, np.array([15, 120, 120]), np.array([42, 255, 255]))

        # Match both the gold coin's colour/texture and its round silhouette.
        # This rejects elixir, green gems, and the hollow Wall Ring artwork.
        region_mask = gold_mask(region)
        for scale in np.arange(0.25, 1.06, 0.025):
            icon = cv2.resize(self.assets["home_gold"], None, fx=scale, fy=scale,
                              interpolation=cv2.INTER_NEAREST)
            if icon.shape[0] > region.shape[0] or icon.shape[1] > region.shape[1]: continue
            mask = gold_mask(icon)
            colour = cv2.matchTemplate(region, icon, cv2.TM_CCORR_NORMED, mask=mask)
            shape = cv2.matchTemplate(region_mask, mask, cv2.TM_CCOEFF_NORMED)
            if np.any((np.nan_to_num(colour, nan=0, posinf=0, neginf=0) >= 0.98)
                      & (np.nan_to_num(shape, nan=0, posinf=0, neginf=0) >= 0.70)):
                return True
        return False

    @staticmethod
    def _wall_label_matches(frame, template, threshold):
        import cv2

        matches = []
        scores = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
        height, width = template.shape[:2]
        for _ in range(12):
            _, confidence, _, (x, y) = cv2.minMaxLoc(scores)
            if confidence < threshold: break
            matches.append((x + width / 2, y + height / 2, width, height))
            scores[max(0, y-height):y+height, max(0, x-width):x+width] = -1
        return matches

    @staticmethod
    def _wall_selection_visible(frame):
        import cv2

        template = Asset_Manager.misc_assets.get("wall_selected_title")
        if template is None:
            return False
        section = Frame_Handler.crop(frame, 0, 0.4, 0.775, 0.86)
        # Match the observed lettering, including the game's antialiasing,
        # while excluding the selected wall's changing scenery.
        title = Frame_Handler.grayscale(template)
        _, lettering = cv2.threshold(Frame_Handler.grayscale(section), 235, 255, cv2.THRESH_BINARY)
        x, y = Frame_Handler.locate(title, lettering, thresh=0.95)
        return x is not None and y is not None

    @staticmethod
    def _wall_prompt_visible(frame):
        template = render_text("Upgrade Wall to", "SupercellMagic", 35)
        x, y = Frame_Handler.locate(template, frame, grayscale=True, thresh=0.72)
        return x is not None and y is not None

    def _wall_gold_upgrade_location(self, frame):
        import cv2

        if not self._wall_selection_visible(frame): return None
        # Anchor to the actual Upgrade label, rather than the full button whose
        # artwork matches elixir more strongly than gold on the current UI.
        label = cv2.resize(self.assets["upgrade"][90:123, 20:177], None,
                           fx=0.9, fy=0.9, interpolation=cv2.INTER_NEAREST)
        matches = self._wall_label_matches(frame, label, 0.86)
        if not matches: return None
        lowest_label = max(y for x, y, w, h in matches)
        valid = []
        for x, y, width, height in matches:
            if lowest_label - y > height: continue # Ignore Upgrade More above.
            top, bottom = max(0, int(y-4.2*height)), min(frame.shape[0], int(y-3*height))
            left, right = max(0, int(x-0.55*width)), min(frame.shape[1], int(x+0.65*width))
            price = frame[top:bottom, left:right]
            icon = frame[top:bottom, max(0, int(x+0.25*width)):right]
            if not self._wall_price_is_red(price) and self._wall_has_gold_icon(icon):
                valid.append((x / frame.shape[1], y / frame.shape[0]))
        return valid[0] if len(valid) == 1 else None

    def _wall_gold_confirm_location(self, frame):
        if not self._wall_prompt_visible(frame): return None
        valid = []
        for x, y, width, height in self._wall_label_matches(frame, self.assets["confirm"], 0.85):
            top, bottom = max(0, int(y+0.4*height)), min(frame.shape[0], int(y+2*height))
            left, right = max(0, int(x-0.5*width)), min(frame.shape[1], int(x+0.65*width))
            # Inspect the current price, excluding the harmless red strike-through
            # on the old, discounted price beneath it.
            price = frame[top:min(bottom, int(y+1.45*height)), left:max(left, int(x+0.25*width))]
            icon = frame[top:bottom, max(0, int(x+0.25*width)):right]
            if not self._wall_price_is_red(price) and self._wall_has_gold_icon(icon):
                valid.append((x / frame.shape[1], y / frame.shape[0]))
        return valid[0] if len(valid) == 1 else None

    def _click_wall_gold_upgrade(self):
        location = self._wall_gold_upgrade_location(Frame_Handler.get_frame(grayscale=False))
        if location is None:
            logger.info("Skipping wall: no unambiguous affordable Gold Upgrade button")
            return False
        Input_Handler.click(*location)
        logger.info("Selected regular Gold for wall upgrade; elixir and Wall Rings excluded")
        return True

    def _click_wall_gold_confirm(self):
        location = self._wall_gold_confirm_location(Frame_Handler.get_frame(grayscale=False))
        if location is None:
            logger.warning("Skipping wall confirmation: affordable Gold payment was not verified")
            return False
        Input_Handler.click(*location)
        logger.info("Wall Gold confirmation requested; purchase still requires verification")
        return True

    @staticmethod
    def _save_wall_diagnostic(stage):
        # Observe the current screen without changing the cached frame used by
        # the existing matching/click path. Diagnostics must not decide actions.
        cached_frame = Frame_Handler.cached_frame
        try:
            Frame_Handler.screenshot(f"home_wall_{stage}.png")
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception:
            logger.warning(f"Could not save wall diagnostic frame: {stage}")
        finally:
            Frame_Handler.cached_frame = cached_frame

    def _click_builder_confirm(self, timeout=5, *, upgrade_name=None,
                               currencies=("builder_gold", "builder_elixir")):
        return click_with_timeout(
            lambda: self._find_builder_confirm(upgrade_name, currencies),
            timeout=timeout
        )

    def _scroll_to_menu_bottom(self, menu_left, menu_right, menu_top, menu_bottom, max_scrolls=10):
        import numpy as np
        menu_center = (menu_left + menu_right) / 2
        for _ in range(max_scrolls):
            menu_prev = Frame_Handler.get_frame_section(menu_left, menu_top, menu_right, menu_bottom, high_contrast=True)
            Input_Handler.swipe_up(x=menu_center, y1=menu_bottom-0.05, y2=menu_top, duration=0, hold_end_time=0)
            menu_curr = Frame_Handler.get_frame_section(menu_left, menu_top, menu_right, menu_bottom, high_contrast=True)
            diff = np.abs(menu_curr - menu_prev).mean() / 255
            if diff < 0.01: break

    def _scroll_to_menu_top(self, menu_left, menu_right, menu_top, menu_bottom, max_scrolls=10):
        import time, numpy as np

        menu_center = (menu_left + menu_right) / 2
        previous = Frame_Handler.get_frame_section(menu_left, menu_top, menu_right, menu_bottom, high_contrast=True)
        for _ in range(max_scrolls):
            Input_Handler.swipe(x1=menu_center, y1=menu_top+0.05,
                                x2=menu_center, y2=menu_bottom-0.05,
                                duration=0.2, hold_end_time=100)
            time.sleep(0.15)
            current = Frame_Handler.get_frame_section(menu_left, menu_top, menu_right, menu_bottom, high_contrast=True)
            difference = np.abs(current.astype(np.int16) - previous.astype(np.int16)).mean() / 255
            if difference < 0.01:
                break
            previous = current

    @staticmethod
    def _save_upgrade_diagnostic(frame, filename):
        try:
            Frame_Handler.save_frame(frame, filename)
        except Exception as error:
            logger.warning(f"Could not save upgrade diagnostic {filename}: {error}")

    def _locate_upgrade_heading(self, template, scope=None):
        if scope in ("builder_buildings", "builder_lab"):
            frame = Frame_Handler.get_frame(grayscale=False)
            if not self._builder_upgrade_menu_visible(frame):
                self._save_upgrade_diagnostic(frame, f"{scope}_heading_missing.png")
                return None, None
        location = Frame_Handler.locate(template, thresh=0.70, grayscale=True, prefilter=True)
        if location[0] is not None and location[1] is not None:
            return location

        frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
        _, left, top, right, bottom = self._get_upgrade_menu(frame, return_bounds=True)
        logger.info("Upgrade heading is offscreen; resetting the menu to the top")
        self._scroll_to_menu_top(left, right, top, bottom)
        frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
        x, y, confidence = Frame_Handler.locate(
            template, frame=frame, thresh=0.70, grayscale=True, prefilter=True, return_confidence=True
        )
        if x is None or y is None:
            logger.warning(f"Upgrade heading was not found after resetting ({scope or 'home_buildings'}, "
                           f"confidence {confidence:.3f}); skipping this scan")
            if scope:
                self._save_upgrade_diagnostic(frame, f"{scope}_heading_missing.png")
        return x, y

    # ============================================================
    # 💰 Resource & Builder Tracking
    # ============================================================

    @staticmethod
    def _regular_available_slots(text, permanent_slots):
        import re

        digits = fix_digits(text.replace(" ", "").replace("/", ""))
        if not re.fullmatch(r"\d{2}", digits):
            raise ValueError(f"Unrecognized slot counter: {text!r}")
        available, total = int(digits[0]), int(digits[1])
        if available > total or total not in (permanent_slots, permanent_slots + 1):
            raise ValueError(f"Unexpected slot counter: {text!r}")
        return max(0, available - max(0, total - permanent_slots))

    @staticmethod
    def _read_regular_slot_counter(section, permanent_slots):
        import cv2, math, re

        # Anchor each digit to the verified separator so OCR cannot read "/"
        # as an extra digit (for example, the real 5/5 counter becoming 575).
        section = Frame_Handler.grayscale(section)
        slash = render_text("/", "SupercellMagic", 24)
        x, y, confidence = Frame_Handler.locate(
            slash, section, grayscale=True, ref="lt", normalize=False,
            return_confidence=True,
        )
        if x is None or y is None or confidence < 0.9:
            raise ValueError("Slot counter separator was not recognized")

        x, y = int(x), int(y)
        height, width = slash.shape[:2]
        top, bottom = max(0, y - 3), min(section.shape[0], y + height + 3)
        digits = []
        for digit_section in (section[top:bottom, :x], section[top:bottom, x + width:]):
            if digit_section.size == 0:
                raise ValueError("Slot counter digit crop is empty")
            # Tiny isolated 1s need a margin and magnification for EasyOCR.
            padded = cv2.copyMakeBorder(digit_section, 8, 8, 8, 8,
                                       cv2.BORDER_CONSTANT, value=0)
            enlarged = cv2.resize(padded, None, fx=3, fy=3,
                                  interpolation=cv2.INTER_NEAREST)
            digit = fix_digits("".join(OCR_Handler.get_text(enlarged)).replace(" ", ""))
            if not re.fullmatch(r"\d", digit):
                if re.fullmatch(r"\d+", digit):
                    raise ValueError(f"Ambiguous slot counter digit: {digit!r}")
                # A real isolated 1 is sometimes read as low-confidence "T".
                # Require a strong, distinct glyph match instead of rewriting it.
                matches = []
                for candidate in range(10):
                    confidences = []
                    for font_size in (24, 26):
                        template = render_text(str(candidate), "SupercellMagic", font_size)
                        confidence = Frame_Handler.locate(
                            template, digit_section, grayscale=True, return_confidence=True,
                        )[2]
                        confidences.append(float(confidence))
                    # Compare distinct digits, never two sizes of the same digit.
                    matches.append((max(confidences), str(candidate)))
                matches.sort(reverse=True)
                confidence, candidate = matches[0]
                margin = confidence - matches[1][0]
                if not math.isfinite(confidence) or not math.isfinite(margin) or confidence < 0.92 or margin < 0.15:
                    raise ValueError(f"Unrecognized slot counter digit: {digit!r}")
                digit = candidate
                logger.info(f"Slot counter glyph fallback: {digit}; confidence={confidence:.3f}, margin={margin:.3f}")
            digits.append(digit)

        return Upgrader._regular_available_slots("/".join(digits), permanent_slots)
    
    def get_home_builders(self, timeout=60, use_cached_frame=False):
            self._observe_slot("home_builders", None)
            import time
            from recovery import active_home_builders
            
            start = time.time()
            while time.time() < start + timeout:
                try:
                    section = Frame_Handler.get_frame_section(0.89, 0.75, -0.07, -0.21, high_contrast=True, use_cached=use_cached_frame)
                    if configs.DEBUG: Frame_Handler.save_frame(section, "home_builders.png")
                    
                    return self._observe_slot("home_builders", self._read_regular_slot_counter(section, active_home_builders()))
                except (KeyboardInterrupt, SystemExit): raise
                except Exception as e:
                    logger.error(f"Upgrader.get_home_builders: {e}")
                time.sleep(0.5)
            logger.error("Upgrader.get_home_builders: Failed to get home builders")
            raise Exception("Failed to get home builders")
    
    def get_builder_builders(self, timeout=60, use_cached_frame=False):
        self._observe_slot("builder_builders", None)
        import time, numpy as np
        
        start = time.time()
        while time.time() < start + timeout:
            try:
                section = Frame_Handler.get_frame_section(0.89, 0.75, -0.07, -0.21, high_contrast=True, use_cached=use_cached_frame)
                if configs.DEBUG: Frame_Handler.save_frame(section, "builder_builders.png")
                
                # Find the backslash
                font_size = 26
                slash = render_text("/", "SupercellMagic", font_size)
                x, y, c = Frame_Handler.locate(
                    slash,
                    section,
                    ref="lc",
                    grayscale=True,
                    return_confidence=True
                )
                if c < 0.9: continue

                section = Frame_Handler.crop(section, 0, 0, x, 1)

                # Determine number by best match to template
                numbers = [
                    render_text(str(i), "SupercellMagic", font_size + j)
                    for j in (-1, 0, 1)
                    for i in range(10)
                ]
                xycs = Frame_Handler.batch_locate(
                    numbers,
                    section,
                    grayscale=True,
                    return_confidence=True
                )
                xs, ys, cs = zip(*xycs)
                if max(cs) < 0.8: continue
                available = np.argmax(cs) % 10
                return self._observe_slot("builder_builders", int(available))
            except (KeyboardInterrupt, SystemExit): raise
            except Exception as e:
                logger.error(f"Upgrader.get_builder_builders: {e}")
            time.sleep(0.5)
        logger.error("Upgrader.get_builder_builders: Failed to get builder builders")
        raise Exception("Failed to get builder builders")

    def home_lab_available(self, timeout=60, use_cached_frame=False):
        self._observe_slot("home_lab", None)
        import time, numpy as np
        
        start = time.time()
        while time.time() < start + timeout:
            try:
                section = Frame_Handler.get_frame_section(0.94, 0.75, -0.02, -0.21, high_contrast=True, use_cached=use_cached_frame)
                if configs.DEBUG: Frame_Handler.save_frame(section, "home_lab.png")
                
                return self._observe_slot("home_lab", self._read_regular_slot_counter(section, 1) > 0)
            except (KeyboardInterrupt, SystemExit): raise
            except Exception as e:
                logger.error(f"Upgrader.home_lab_available: {e}")
            time.sleep(0.5)
        logger.error("Upgrader.home_lab_available: Failed to get home lab availability")
        raise Exception("Failed to get home lab availability")

    def builder_lab_available(self, timeout=60, use_cached_frame=False):
        self._observe_slot("builder_lab", None)
        import time, numpy as np
        
        start = time.time()
        while time.time() < start + timeout:
            try:
                section = Frame_Handler.get_frame_section(0.94, 0.75, -0.02, -0.21, high_contrast=True, use_cached=use_cached_frame)
                if configs.DEBUG: Frame_Handler.save_frame(section, "builder_lab.png")
                
                # Find the backslash
                font_size = 26
                slash = render_text("/", "SupercellMagic", font_size)
                x, y, c = Frame_Handler.locate(
                    slash,
                    section,
                    ref="lc",
                    grayscale=True,
                    return_confidence=True
                )
                if c < 0.9: continue

                section = Frame_Handler.crop(section, 0, 0, x, 1)

                # Determine number by best match to template
                numbers = [
                    render_text(str(i), "SupercellMagic", font_size + j)
                    for j in (-1, 0, 1)
                    for i in range(10)
                ]
                xycs = Frame_Handler.batch_locate(
                    numbers,
                    section,
                    grayscale=True,
                    return_confidence=True
                )
                xs, ys, cs = zip(*xycs)
                if max(cs) < 0.8: continue
                available = np.argmax(cs) % 10
                return self._observe_slot("builder_lab", bool(available > 0))
            except (KeyboardInterrupt, SystemExit): raise
            except Exception as e:
                logger.error(f"Upgrader.builder_lab_available: {e}")
            time.sleep(0.5)
        logger.error("Upgrader.builder_lab_available: Failed to get builder lab availability")
        raise Exception("Failed to get builder lab availability")
    
    @require_exit(x=0.99, y=0.01)
    def pet_house_available(self, timeout=60, use_cached_frame=False):
            self._observe_slot("pet_house", None)
            import time, numpy as np
            
            self._click_build_button()
            time.sleep(0.5)
            start = time.time()
            while time.time() < start + timeout:
                try:
                    section = Frame_Handler.get_frame_section(0.95, 0.94, -0.02, -0.02, high_contrast=True, use_cached=use_cached_frame)
                    if configs.DEBUG: Frame_Handler.save_frame(section, "pet_house.png")
                    
                    # Find the backslash
                    font_size = 16
                    slash = render_text("/", "SupercellMagic", font_size)
                    x, y, c = Frame_Handler.locate(
                        slash,
                        section,
                        ref="lc",
                        grayscale=True,
                        return_confidence=True
                    )
                    if c < 0.9: continue

                    section = Frame_Handler.crop(section, 0, 0, x, 1)

                    # Determine number by best match to template
                    numbers = [
                        render_text(str(i), "SupercellMagic", font_size + j)
                        for j in (-1, 0, 1)
                        for i in range(10)
                    ]
                    xycs = Frame_Handler.batch_locate(
                        numbers,
                        section,
                        grayscale=True,
                        return_confidence=True
                    )
                    xs, ys, cs = zip(*xycs)
                    if max(cs) < 0.8: continue
                    available = np.argmax(cs) % 10
                    return self._observe_slot("pet_house", bool(available > 0))
                except (KeyboardInterrupt, SystemExit): raise
                except Exception as e:
                    logger.error(f"Upgrader.pet_house_available: {e}")
                time.sleep(0.5)
            logger.error("Upgrader.pet_house_available: Failed to get pet house availability")
            raise Exception("Failed to get pet house availability")

    def collect_builder_attack_elixir(self):
        import time

        credit_before = runtime_snapshot("cart_before")
        
        # Align view to top right corner
        Input_Handler.zoom(dir="out")
        for _ in range(3):
            Input_Handler.swipe_down(duration=0)
        for _ in range(3):
            Input_Handler.swipe_left(duration=0)
        Input_Handler.swipe_left(duration=0, hold_end_time=500)
        time.sleep(0.5)
        
        # Open elixir cart menu
        Input_Handler.click(0.61, 0.47)
        time.sleep(0.5)
        
        # Collect elixir
        x, y = Frame_Handler.locate(self.assets["collect"], grayscale=False, thresh=0.9)
        cart_evidence = runtime_cart_evidence(x is not None and y is not None)
        if x is not None and y is not None:
            Input_Handler.click(x, y)
            cart_evidence["collect_clicked"] = True
            time.sleep(0.1)
        Input_Handler.click_exit(n=5, delay=0.1)
        credit_after = runtime_snapshot("cart_after")
        runtime_credit_record("cart_collection_credit", credit_before, credit_after, cart_evidence)

    # ============================================================
    # 🧱 Upgrade Management
    # ============================================================

    def _get_suggested_upgrade_template(self):
        template = render_text("Suggested upgrades", "SupercellMagic", 15, color=(195, 172, 166))
        return template
    
    def _get_pet_assigned_templates(self):
        assigned_template = render_text("Assigned", "SupercellMagic", 15, color=(195, 172, 166))
        unassigned_template = render_text("Unassigned", "SupercellMagic", 15, color=(195, 172, 166))
        return assigned_template, unassigned_template
    
    def _get_assistant_available_template(self):
        return render_text("Available", "CCBackBeat", 25)
    
    def _get_upgrade_templates(self, upgrade_text, include_new=True, font_size=17):
        templates = [render_text(text, "SupercellMagic", font_size) for text in upgrade_text]
        if include_new:
            templates += [render_text(text, "SupercellMagic", font_size, color=(180, 247, 86)) for text in upgrade_text]
        return templates
    
    def _get_sufficient_resources(self, section):
        return not check_color((255, 123, 114), section, tol=10)

    def _get_upgrade_name(self, categories=["all"]):
        return self._recognize_upgrade_name(Frame_Handler.get_frame(grayscale=False), categories)

    def _get_upgrade_menu(self, frame, return_bounds=False, pet_house=False):
        menu_left = 0.775 if not pet_house else 0.8
        menu_top = 0.06
        menu_right = 1.0
        menu_bottom = 0.9
        menu = Frame_Handler.crop(frame, menu_left, menu_top, menu_right, menu_bottom)
        if return_bounds: return menu, menu_left, menu_top, menu_right, menu_bottom
        return menu

    def _get_potential_upgrade_locs(self, menu, exclude_new=False):
        import numpy as np
        from scipy.ndimage import gaussian_filter1d
        
        def profile_bounds(profile):
            bounds = []
            prev_val = 0
            for i, val in enumerate(profile):
                if prev_val == 0 and val == 1:
                    bounds.append(i)
                if prev_val == 1 and val == 0:
                    bounds.append(i)
                prev_val = val
            if prev_val == 1:
                bounds.append(len(profile))
            bounds = np.array(bounds).reshape((-1, 2))
            centers = (bounds[:, 0] + bounds[:, 1]) / 2
            return bounds, centers
        
        menu_white = filter_color([255, 255, 255], menu, tol=0, return_mask=True)[1]
        menu_green = filter_color([180, 247, 86], menu, tol=0, return_mask=True)[1]
        # menu_red = filter_color((255, 123, 114), menu, tol=0, return_mask=True)[1]
        white_profile = np.where(gaussian_filter1d(menu_white.mean(axis=1), sigma=1) > 0.01, 1, 0)
        green_profile = np.where(gaussian_filter1d(menu_green.mean(axis=1), sigma=1) > 0.01, 1, 0)
        # red_profile = np.where(gaussian_filter1d(menu_red.mean(axis=1), sigma=1) > 0.01, 1, 0)
        white_bounds, white_centers = profile_bounds(white_profile)
        green_bounds, green_centers = profile_bounds(green_profile)
        # red_bounds, red_centers = profile_bounds(red_profile)
        potential_y_locs = [] # in pixels
        
        for i in range(len(white_centers)-1):
            wc = white_centers[i]
            wc_next = white_centers[i+1]
            if (abs(wc_next - wc) < 50) and (not exclude_new or all(abs(green_centers - wc) > 50)):
                potential_y_locs.append(wc)
        return np.array(potential_y_locs)

    def _find_builder_confirm(self, upgrade_name=None, currencies=("builder_gold", "builder_elixir")):
        return self._payment_confirm_location(
            Frame_Handler.get_frame(grayscale=False), upgrade_name, currencies)

    def _scroll_locate_upgrade(self, locate_func, menu_left, menu_right, menu_top, menu_bottom, dir="down"):
        # First two return values of locate_func should be x and y of located upgrade
        import time, numpy as np
        menu_center = (menu_left + menu_right) / 2
        res = locate_func()
        if res[0] is None or res[1] is None:
            prev_section = Frame_Handler.get_frame_section(menu_left, menu_top, menu_right, menu_bottom, high_contrast=True, thresh=255)
            for _ in range(20):
                if dir == "down":
                    y1, y2 = menu_bottom-0.075, menu_top
                elif dir == "up":
                    y1, y2 = menu_top+0.075, menu_bottom
                Input_Handler.swipe(x1=menu_center, y1=y1, x2=menu_center, y2=y2, duration=0, hold_end_time=100)
                time.sleep(0.1)
                
                # Check if at end of upgrade menu
                section = Frame_Handler.get_frame_section(menu_left, menu_top, menu_right, menu_bottom, high_contrast=True, thresh=255)
                diff = np.abs(section - prev_section).mean() / 255
                if diff < 0.01: break
                prev_section = section
                
                res = locate_func()
                if res[0] is not None and res[1] is not None: break
        return res
    
    @require_exit(x=0.99, y=0.01)
    def home_random_upgrade(self, allow_walls=True):
        import time, numpy as np

        try:
            # Open upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_home_builders()
            time.sleep(0.5)
            
            # Locate menu boundaries
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template)
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            town_hall_template = [render_text("Town Hall", "SupercellMagic", 17)]
            hero_templates = [render_text(text, "SupercellMagic", 17) for text in get_cached_vocab()["heroes"]]
            seasonal_defense_template = [render_text("Crafting Station", "SupercellMagic", 17)]
            wall_templates = [] if allow_walls else self._get_upgrade_templates(["Wall"], include_new=False)
            heros_excluded = Task_Handler.excluded("heroes")
            
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                menu = Frame_Handler.crop(frame, menu_left, menu_top, menu_right, menu_bottom)
                # x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)

                # Find a valid upgrade
                potential_y_locs = self._get_potential_upgrade_locs(menu, exclude_new=True)
                if len(potential_y_locs) == 0: return None, None
                potential_y_locs = potential_y_locs / WINDOW_DIMS[1] + menu_top
                # if y_sug is not None: potential_y_locs = potential_y_locs[potential_y_locs > y_sug]
                
                # Locate invalid upgrades
                invalid_templates = town_hall_template + hero_templates + seasonal_defense_template + wall_templates
                locs = Frame_Handler.batch_locate(invalid_templates, menu, thresh=0.75, ref="lc", null_val=-1, grayscale=True, normalize=False, return_all=True)
                town_hall_loc, hero_locs, seasonal_defense_locs, wall_locs = chunk_list(locs, [1, len(hero_templates), 1, len(wall_templates)])
                invalid_locs = town_hall_loc[0] + seasonal_defense_locs[0]
                for locs in wall_locs: invalid_locs += locs
                town_hall_loc = town_hall_loc[0][0]
                if heros_excluded:
                    for locs in hero_locs: invalid_locs += locs
                invalid_y_locs = np.array(invalid_locs)[:, 1] / WINDOW_DIMS[1] + menu_top

                # Choose an upgrade
                valid_y_locs = [y for y in potential_y_locs if min(abs(invalid_y_locs - y)) > 0.02]

                # Prioritize discounted upgrades
                discounted_upgrades = []
                # if len(valid_y_locs) > 0:
                #     discounted_locs = Frame_Handler.locate(self.assets["green_tag"], menu, thresh=0.80, grayscale=False, normalize=False, return_all=True)
                #     for x, y in discounted_locs:
                #         if len(valid_y_locs) == 0: break
                #         if x is None or y is None: continue
                #         y_global = y / WINDOW_DIMS[1] + menu_top
                #         min_idx = np.argmin(abs(valid_y_locs - y_global))
                #         if abs(valid_y_locs[min_idx] - y_global) < 0.02:
                #             discounted_upgrades.append(valid_y_locs[min_idx])
                #             valid_y_locs = np.delete(valid_y_locs, min_idx)

                if len(discounted_upgrades) > 0:
                    x_upgrade, y_upgrade = menu_center, np.random.choice(discounted_upgrades)
                elif len(valid_y_locs) > 0:
                    x_upgrade, y_upgrade = menu_center, np.random.choice(valid_y_locs)
                else:
                    x_upgrade, y_upgrade = None, None

                if x_upgrade is None or y_upgrade is None:
                    # If no valid upgrades found but town hall is found, then upgrade it
                    if town_hall_loc != (-1, -1) and min(abs(town_hall_loc[1] - potential_y_locs)) < 0.02:
                        x_upgrade, y_upgrade = menu_center, town_hall_loc[1]
                    else: return None, None
                return x_upgrade, y_upgrade
            
            # Choose an upgrade
            x_upgrade, y_upgrade = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            if x_upgrade is None or y_upgrade is None: return None
            Input_Handler.click(x_upgrade, y_upgrade)
            time.sleep(0.5)
            
            # Try to click upgrade button (only for walls)
            selection = Frame_Handler.get_frame(grayscale=False)
            if dismiss_blocked_hero_panel(selection):
                return None
            wall_selected = self._wall_selection_visible(selection)
            if wall_selected:
                if not self._click_wall_gold_upgrade(): return None
            else:
                self._click_upgrade(0.5)
            time.sleep(0.5)
            
            # Get upgrade name
            upgrade_name = self._get_upgrade_name([
                "buildings/home-village",
                "traps/home-village",
                "heroes",
                "guardians",
            ])
            if not allow_walls and upgrade_name == "wall":
                logger.info("Holding wall upgrades while the home laboratory remains idle")
                return None
            
            # Hero upgrades go directly to confirm screen now
            in_hero_hall = upgrade_name in get_cached_vocab()["heroes"]
            if in_hero_hall and Task_Handler.excluded("heros"): return None
            
            # Click confirm button
            wall_prompt = self._wall_prompt_visible(Frame_Handler.get_frame(grayscale=False, use_cached=True))
            if wall_selected or upgrade_name == "wall" or wall_prompt:
                if not allow_walls or not self._click_wall_gold_confirm(): return None
                upgrade_name = "wall"
            elif not self._click_home_confirm(upgrade_name=upgrade_name): return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.home_random_upgrade:")
            return None

    @require_exit(x=0.99, y=0.01)
    def home_specified_upgrade(self, upgrade_text):
        import time, numpy as np
        
        try:
            # Render templates
            if type(upgrade_text) == str: upgrade_text = [upgrade_text]
            if Task_Handler.excluded("heroes"):
                upgrade_text = list(set(upgrade_text) - set(get_cached_vocab()["heroes"]))
            if len(upgrade_text) == 0: return None
            wall_priority = all(name.casefold() == "wall" for name in upgrade_text)
            templates = self._get_upgrade_templates(upgrade_text, include_new=False)
            np.random.shuffle(templates)
            
            # Open upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_home_builders()
            time.sleep(0.5)
            
            # Find suggested upgrades label
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template)
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2
            
            # Move ongoing upgrades out of view
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            # Find upgrade text
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)
                res = Frame_Handler.batch_locate(templates, frame, thresh=0.70, ref="lc", return_all=True, grayscale=False, prefilter=True)
                non_discounted_upgrades = []
                for items in res:
                    for x, y in items:
                        if (
                            x is not None and y is not None
                            and menu_left <= x < menu_right and menu_top <= y
                            and (y_sug is None or (y_sug is not None and y > y_sug))
                            and y + 0.025 < menu_bottom
                        ):
                            section = Frame_Handler.crop(frame, menu_left, y, menu_right, y+0.025)
                            sufficient_resources = self._get_sufficient_resources(section)
                            if sufficient_resources:
                                non_discounted_upgrades.append((x, y))
                                continue

                                # Or if it is aligned to green discount tag
                                tag_x, tag_y = Frame_Handler.locate(self.assets["green_tag"], section, thresh=0.80, grayscale=False, ref="rc", normalize=False)
                                if tag_x is not None and tag_y is not None and abs(x - (menu_left + tag_x/WINDOW_DIMS[1])) < 0.02:
                                    return x, y # Prioritize discounted upgrades
                
                if len(non_discounted_upgrades) > 0:
                    return non_discounted_upgrades[0]
                return None, None
            
            x, y = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            
            if x is None or y is None: return None
            if wall_priority:
                logger.info(f"Wall priority selected menu row at ({x:.4f}, {y:.4f})")
                self._save_wall_diagnostic("before_selection")
            Input_Handler.click(x, y)
            time.sleep(0.5)
            if wall_priority:
                self._save_wall_diagnostic("after_selection")
            
            # Try to click upgrade button (only for walls)
            selection = Frame_Handler.get_frame(grayscale=False)
            if not wall_priority and dismiss_blocked_hero_panel(selection):
                return None
            wall_selected = wall_priority or self._wall_selection_visible(selection)
            upgrade_clicked = self._click_wall_gold_upgrade() if wall_selected else self._click_upgrade(0.5)
            time.sleep(0.5)
            if wall_priority:
                logger.info(f"Wall upgrade-button match/click outcome: {upgrade_clicked}")
                self._save_wall_diagnostic("after_upgrade_button")
            if wall_selected and not upgrade_clicked: return None
            
            # Get upgrade name
            try:
                upgrade_name = self._get_upgrade_name([
                    "buildings/home-village",
                    "traps/home-village",
                    "heroes",
                    "guardians",
                ])
            except AssertionError:
                if not wall_selected and Frame_Handler.cached_frame is not None:
                    frame = Frame_Handler.cached_frame
                    if dismiss_blocked_hero_panel(frame):
                        return None
                    self._save_upgrade_diagnostic(frame, "home_specified_upgrade_name_missing.png")
                raise
            
            # Hero upgrades go directly to confirm screen now
            in_hero_hall = upgrade_name in get_cached_vocab()["heroes"]
            if in_hero_hall:
                if Task_Handler.excluded("heroes"): return None
            
            # Click confirm button
            if wall_priority:
                logger.info(f"Wall priority prompt recognized as: {upgrade_name}")
                self._save_wall_diagnostic("before_confirm")
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            wall_prompt = self._wall_prompt_visible(frame)
            if not wall_selected and upgrade_name != "wall" and not wall_prompt:
                if dismiss_blocked_hero_panel(frame):
                    return None
                self._save_upgrade_diagnostic(frame, "home_specified_upgrade_before_confirm.png")
            confirm_clicked = (self._click_wall_gold_confirm()
                               if wall_selected or upgrade_name == "wall" or wall_prompt
                               else self._click_home_confirm(upgrade_name=upgrade_name))
            if wall_priority:
                logger.info(f"Wall confirmation match/click outcome: {confirm_clicked}; purchase not yet verified")
                self._save_wall_diagnostic("after_confirm")
            if not confirm_clicked: return None
            if wall_selected or wall_prompt: upgrade_name = "wall"
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.home_specified_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def home_upgrade(self, allow_walls=True):
        if not Task_Handler.excluded("home_base_priority"):
            for priority_level in configs.HOME_BASE_UPGRADE_PRIORITY:
                if not allow_walls:
                    if isinstance(priority_level, str): priority_level = [priority_level]
                    priority_level = [name for name in priority_level if name.casefold() != "wall"]
                    if not priority_level: continue
                upgrade_name = self.home_specified_upgrade(priority_level)
                if upgrade_name is not None: return upgrade_name
        return self.home_random_upgrade(allow_walls=allow_walls)
    
    @require_exit(x=0.99, y=0.01)
    def assign_builder_apprentice(self):
        import time
        
        try:
            # Open upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_home_builders()
            time.sleep(0.5)
            
            # Find assistant available label
            xys = Frame_Handler.locate(self._get_assistant_available_template(), thresh=0.8, return_all=True)
            xys = sorted(xys, key=lambda pair: pair[1])
            if len(xys) == 0: return
            x, y = xys[0]
            if x is None or y is None: return

            Input_Handler.click(x, y)
            time.sleep(0.5)
            
            # Find assign assistant label
            xys = Frame_Handler.locate(self.assets["assign_assistant"], thresh=0.9, grayscale=False, return_all=True)
            if len(xys) == 0: return
            
            x, y = sorted(xys, key=lambda pair: pair[1])[0]
            if x is None or y is None: return
            
            Input_Handler.click(x, y)
            time.sleep(0.5)
            
            # Find confirm button
            x, y = Frame_Handler.locate(self.assets["confirm_assistant"], grayscale=False, thresh=0.9)
            if x is None or y is None: return
            
            Input_Handler.click(x, y)
            time.sleep(0.5)
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.assign_builder_apprentice:")
    
    @require_exit(x=0.99, y=0.01)
    def home_lab_random_upgrade(self):
        import time, numpy as np
        
        try:
            # Open lab upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_home_lab()
            time.sleep(0.5)
            
            # Locate menu boundaries
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template, "home_lab")
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2
            
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                menu = Frame_Handler.crop(frame, menu_left, menu_top, menu_right, menu_bottom)
                # x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)

                # Find a valid upgrade
                potential_y_locs = self._get_potential_upgrade_locs(menu)
                if len(potential_y_locs) == 0: return None, None
                potential_y_locs = potential_y_locs / WINDOW_DIMS[1] + menu_top
                # if y_sug is not None: potential_y_locs = potential_y_locs[potential_y_locs > y_sug]

                # Determine discounted upgrades
                discounted_upgrades = []
                # discounted_locs = Frame_Handler.locate(self.assets["green_tag"], menu, thresh=0.80, grayscale=False, return_all=True, normalize=False)
                # for x, y in discounted_locs:
                #     if len(potential_y_locs) == 0: break
                #     if x is None or y is None: continue
                #     y_global = y / WINDOW_DIMS[1] + menu_top
                #     min_idx = np.argmin(abs(potential_y_locs - y_global))
                #     if abs(potential_y_locs[min_idx] - y_global) < 0.02:
                #         discounted_upgrades.append(potential_y_locs[min_idx])
                #         potential_y_locs = np.delete(potential_y_locs, min_idx)

                # Choose an upgrade
                if len(discounted_upgrades) > 0:
                    return menu_center, np.random.choice(discounted_upgrades)
                return menu_center, np.random.choice(potential_y_locs)
            
            x_upgrade, y_upgrade = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            if x_upgrade is None or y_upgrade is None: return None
            Input_Handler.click(x_upgrade, y_upgrade)
            time.sleep(0.5)
            
            # Get upgrade name
            upgrade_name = self._get_upgrade_name([
                "troops",
                "spells",
            ])

            # Click confirm button
            Frame_Handler.screenshot("home_lab_before_confirm.png")
            if not self._click_home_confirm(upgrade_name=upgrade_name, currencies=("elixir", "dark_elixir")):
                logger.warning("Home research confirmation button was not recognized")
                return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.home_lab_random_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def home_lab_specified_upgrade(self, upgrade_text):
        import time, numpy as np
        
        try:
            # Render templates
            if type(upgrade_text) == str: upgrade_text = [upgrade_text]
            if len(upgrade_text) == 0: return None
            templates = self._get_upgrade_templates(upgrade_text, include_new=True)
            np.random.shuffle(templates)
            
            # Open lab upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_home_lab()
            time.sleep(0.5)
            
            # Find suggested upgrades label
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template, "home_lab")
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2
            
            # Move ongoing upgrades out of view
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            # Find upgrade text
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)
                xys = Frame_Handler.batch_locate(templates, frame, thresh=0.70, ref="lc", grayscale=True, prefilter=True)
                non_discounted_upgrades = []
                for x, y in xys:
                    if (
                        x is not None and y is not None
                        and (y_sug is None or (y_sug is not None and y > y_sug))
                        and y + 0.025 < menu_bottom
                    ):
                        section = Frame_Handler.crop(frame, menu_left, y, menu_right, y+0.025)
                        sufficient_resources = self._get_sufficient_resources(section)
                        if sufficient_resources:
                            non_discounted_upgrades.append((x, y))
                            continue

                            # Or if it is aligned to green discount tag
                            tag_x, tag_y = Frame_Handler.locate(self.assets["green_tag"], section, thresh=0.80, grayscale=False, ref="rc", normalize=False)
                            if tag_x is not None and tag_y is not None and abs(x - (menu_left + tag_x/WINDOW_DIMS[1])) < 0.02:
                                return x, y # Prioritize discounted upgrades
                
                if len(non_discounted_upgrades) > 0:
                    return non_discounted_upgrades[0]
                return None, None
            
            x, y = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            
            if x is None or y is None: return None
            Input_Handler.click(x, y)
            time.sleep(0.5)
            
            # Get upgrade name
            upgrade_name = self._get_upgrade_name([
                "troops",
                "spells",
            ])
            
            # Click confirm button
            Frame_Handler.screenshot("home_lab_before_confirm.png")
            if not self._click_home_confirm(upgrade_name=upgrade_name, currencies=("elixir", "dark_elixir")):
                logger.warning("Home research confirmation button was not recognized")
                return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.home_lab_specified_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def home_lab_upgrade(self):
        if not Task_Handler.excluded("home_lab_priority"):
            for priority_level in configs.HOME_LAB_UPGRADE_PRIORITY:
                upgrade_name = self.home_lab_specified_upgrade(priority_level)
                if upgrade_name is not None: return upgrade_name
        return self.home_lab_random_upgrade()

    @require_exit(x=0.99, y=0.01)
    def assign_lab_assistant(self):
        import time
        
        try:
            # Open upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_home_lab()
            time.sleep(0.5)
            
            # Find assistant available label
            xys = Frame_Handler.locate(self._get_assistant_available_template(), thresh=0.8, return_all=True)
            xys = sorted(xys, key=lambda pair: pair[1])
            if len(xys) == 0: return
            x, y = xys[0]
            if x is None or y is None: return
            
            Input_Handler.click(x, y)
            time.sleep(0.5)
            
            # Find assign assistant label
            xys = Frame_Handler.locate(self.assets["assign_assistant"], thresh=0.9, grayscale=False, return_all=True)
            if len(xys) == 0: return
            
            x, y = sorted(xys, key=lambda pair: pair[1])[0]
            if x is None or y is None: return
            
            Input_Handler.click(x, y)
            time.sleep(0.5)
            
            # Find confirm button
            x, y = Frame_Handler.locate(self.assets["confirm_assistant"], grayscale=False, thresh=0.9)
            if x is None or y is None: return
            
            Input_Handler.click(x, y)
            time.sleep(0.5)
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.assign_lab_assistant:")
    
    @require_exit(x=0.99, y=0.01)
    def pet_house_random_upgrade(self):
        import time, numpy as np
        
        try:
            # Open lab upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_pet_house()
            time.sleep(0.5)
            
            # Locate menu boundaries
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True, pet_house=True)
            menu_center = (menu_left + menu_right) / 2
            a_template, ua_template = self._get_pet_assigned_templates()
            xy_a, xy_ua = Frame_Handler.batch_locate([a_template, ua_template], thresh=0.70, grayscale=True, prefilter=True)
            if (xy_a[0] is None or xy_a[1] is None) and (xy_ua[0] is None or xy_ua[1] is None): return None
            y_a = xy_a[1] if xy_a[1] is not None else 1.0
            y_ua = xy_ua[1] if xy_ua[1] is not None else 1.0
            y_start = min(y_a, y_ua)
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_start, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                menu = Frame_Handler.crop(frame, menu_left, menu_top, menu_right, menu_bottom)

                # Find a valid upgrade
                potential_y_locs = self._get_potential_upgrade_locs(menu)
                if len(potential_y_locs) == 0: return None, None
                potential_y_locs = potential_y_locs / WINDOW_DIMS[1] + menu_top

                # Determine discounted upgrades
                discounted_upgrades = []
                # discounted_locs = Frame_Handler.locate(self.assets["green_tag"], menu, thresh=0.80, grayscale=False, return_all=True, normalize=False)
                # for x, y in discounted_locs:
                #     if len(potential_y_locs) == 0: break
                #     if x is None or y is None: continue
                #     y_global = y / WINDOW_DIMS[1] + menu_top
                #     min_idx = np.argmin(abs(potential_y_locs - y_global))
                #     if abs(potential_y_locs[min_idx] - y_global) < 0.02:
                #         discounted_upgrades.append(potential_y_locs[min_idx])
                #         potential_y_locs = np.delete(potential_y_locs, min_idx)

                # Choose an upgrade
                if len(discounted_upgrades) > 0:
                    return menu_center, np.random.choice(discounted_upgrades)
                return menu_center, np.random.choice(potential_y_locs)
            
            x_upgrade, y_upgrade = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            if x_upgrade is None or y_upgrade is None: return None
            Input_Handler.click(x_upgrade, y_upgrade)
            time.sleep(0.5)
            
            # Get upgrade name
            upgrade_name = self._get_upgrade_name(["pets"])

            # Click confirm button
            if not self._click_home_confirm(upgrade_name=upgrade_name, currencies=("dark_elixir",)): return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.pet_house_random_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def pet_house_specified_upgrade(self, upgrade_text):
        import time, numpy as np
        
        try:
            # Render templates
            if type(upgrade_text) == str: upgrade_text = [upgrade_text]
            if len(upgrade_text) == 0: return None
            templates = self._get_upgrade_templates(upgrade_text, include_new=True)
            np.random.shuffle(templates)
            
            # Open lab upgrade list menu
            self._click_build_button()
            time.sleep(0.5)
            self._click_pet_house()
            time.sleep(0.5)
            
            # Locate menu boundaries
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True, pet_house=True)
            menu_center = (menu_left + menu_right) / 2
            a_template, ua_template = self._get_pet_assigned_templates()
            xy_a, xy_ua = Frame_Handler.batch_locate([a_template, ua_template], thresh=0.70, grayscale=True, prefilter=True)
            if (xy_a[0] is None or xy_a[1] is None) and (xy_ua[0] is None or xy_ua[1] is None): return None
            y_a = xy_a[1] if xy_a[1] is not None else 1.0
            y_ua = xy_ua[1] if xy_ua[1] is not None else 1.0
            y_start = min(y_a, y_ua)
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_start, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            # Find upgrade text
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                menu = Frame_Handler.crop(frame, menu_left, menu_top, menu_right, menu_bottom)
                
                # Valid locations
                potential_y_locs = self._get_potential_upgrade_locs(menu, exclude_new=True)
                if len(potential_y_locs) == 0: return None, None
                potential_y_locs = potential_y_locs / WINDOW_DIMS[1] + menu_top
                
                xys = Frame_Handler.batch_locate(templates, frame, thresh=0.70, ref="lc", grayscale=False, prefilter=True)
                non_discounted_upgrades = []
                for x, y in xys:
                    if (
                        x is not None and y is not None
                        and (abs(y - potential_y_locs).min() < 0.01)
                        and y + 0.025 < menu_bottom
                    ):
                        section = Frame_Handler.crop(frame, menu_left, y, menu_right, y+0.025)
                        sufficient_resources = self._get_sufficient_resources(section)
                        if sufficient_resources:
                            non_discounted_upgrades.append((x, y))
                            continue

                            # Or if it is aligned to green discount tag
                            tag_x, tag_y = Frame_Handler.locate(self.assets["green_tag"], section, thresh=0.80, grayscale=False, ref="rc", normalize=False)
                            if tag_x is not None and tag_y is not None and abs(x - (menu_left + tag_x/WINDOW_DIMS[1])) < 0.02:
                                return x, y # Prioritize discounted upgrades
                
                if len(non_discounted_upgrades) > 0:
                    return non_discounted_upgrades[0]
                return None, None
            
            x, y = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            
            if x is None or y is None: return None
            Input_Handler.click(x, y)
            time.sleep(0.5)
            
            # Get upgrade name
            upgrade_name = self._get_upgrade_name(["pets"])
            
            # Click confirm button
            if not self._click_home_confirm(upgrade_name=upgrade_name, currencies=("dark_elixir",)): return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.pet_house_specified_upgrade:")
            return None

    @require_exit(x=0.99, y=0.01)
    def pet_house_upgrade(self):
        if not Task_Handler.excluded("pet_house_priority"):
            for priority_level in configs.PET_HOUSE_UPGRADE_PRIORITY:
                upgrade_name = self.pet_house_specified_upgrade(priority_level)
                if upgrade_name is not None: return upgrade_name
        return self.pet_house_random_upgrade()
    
    @require_exit(x=0.99, y=0.01)
    def builder_random_upgrade(self):
        import time, re, numpy as np
        
        try:
            # Open upgrade list menu
            if not self._open_builder_upgrade_list(self._click_builder_builders):
                return None
            
            # Locate menu boundaries
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template, "builder_buildings")
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                menu = Frame_Handler.crop(frame, menu_left, menu_top, menu_right, menu_bottom)
                # x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)

                # Find a valid upgrade
                potential_y_locs = self._get_potential_upgrade_locs(menu, exclude_new=True)
                if len(potential_y_locs) == 0: return None, None
                potential_y_locs = potential_y_locs / WINDOW_DIMS[1] + menu_top
                # if y_sug is not None: potential_y_locs = potential_y_locs[potential_y_locs > y_sug]
                
                # Determine discounted upgrades
                discounted_upgrades = []
                # discounted_locs = Frame_Handler.locate(self.assets["green_tag"], menu, thresh=0.80, grayscale=False, return_all=True, normalize=False)
                # for x, y in discounted_locs:
                #     if len(potential_y_locs) == 0: break
                #     if x is None or y is None: continue
                #     y_global = y / WINDOW_DIMS[1] + menu_top
                #     min_idx = np.argmin(abs(potential_y_locs - y_global))
                #     if abs(potential_y_locs[min_idx] - y_global) < 0.02:
                #         discounted_upgrades.append(potential_y_locs[min_idx])
                #         potential_y_locs = np.delete(potential_y_locs, min_idx)

                # Choose an upgrade
                if len(discounted_upgrades) > 0:
                    return menu_center, np.random.choice(discounted_upgrades)
                return menu_center, np.random.choice(potential_y_locs)
            
            x_upgrade, y_upgrade = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            if x_upgrade is None or y_upgrade is None: return None
            
            # Get upgrade name
            section = Frame_Handler.get_frame_section(menu_left, y_upgrade - 0.025, menu_center, y_upgrade + 0.025, high_contrast=True)
            upgrade_name = spell_check(re.sub(r"\s*x\d+$", "", OCR_Handler.get_text(section)[0].lower()), ["buildings/builder-base", "traps/builder-base"], phrase_level=True)
            
            # Try to click upgrade button (only for walls)
            self._click_upgrade(0.5)
            time.sleep(0.5)
            
            # Select upgrade
            Input_Handler.click(x_upgrade, y_upgrade)
            
            # Click confirm button
            if not self._click_builder_confirm(upgrade_name=upgrade_name): return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.builder_random_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def builder_specified_upgrade(self, upgrade_text):
        import time, numpy as np
        
        try:
            # Render templates
            if type(upgrade_text) == str: upgrade_text = [upgrade_text]
            if len(upgrade_text) == 0: return None
            templates = self._get_upgrade_templates(upgrade_text, include_new=False)
            combined = list(zip(templates, upgrade_text))
            np.random.shuffle(combined)
            templates, upgrade_text = zip(*combined)
            
            # Open upgrade list menu
            if not self._open_builder_upgrade_list(self._click_builder_builders):
                return None
            
            # Find suggested upgrades label
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template, "builder_buildings")
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2

            # Move ongoing upgrades out of view
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            # Find upgrade text
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)
                xys = Frame_Handler.batch_locate(templates, frame, thresh=0.80, ref="lc", grayscale=True)
                non_discounted_upgrades = []
                for (x, y), name in zip(xys, upgrade_text):
                    if (
                        x is not None and y is not None
                        and (y_sug is None or (y_sug is not None and y > y_sug))
                        and y + 0.025 < menu_bottom
                    ):
                        section = Frame_Handler.crop(frame, menu_left, y, menu_right, y+0.025)
                        sufficient_resources = self._get_sufficient_resources(section)
                        if sufficient_resources:
                            non_discounted_upgrades.append((x, y, name))
                            continue
                            
                            # Or if it is aligned to green discount tag
                            tag_x, tag_y = Frame_Handler.locate(self.assets["green_tag"], section, thresh=0.80, grayscale=False, ref="rc", normalize=False)
                            if tag_x is not None and tag_y is not None and abs(x - (menu_left + tag_x/WINDOW_DIMS[1])) < 0.02:
                                return x, y, name # Prioritize discounted upgrades

                if len(non_discounted_upgrades) > 0:
                    return non_discounted_upgrades[0]
                return None, None, None
            
            x, y, upgrade_name = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up"
            )
            
            if x is None or y is None: return None
            Input_Handler.click(x, y)
            time.sleep(0.5)
            
            # Try to click upgrade button (only for walls)
            self._click_upgrade(0.5)
            time.sleep(0.5)
            
            # Click confirm button
            if not self._click_builder_confirm(upgrade_name=upgrade_name): return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.builder_specified_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def builder_upgrade(self):
        if not Task_Handler.excluded("builder_base_priority"):
            for priority_level in configs.BUILDER_BASE_UPGRADE_PRIORITY:
                upgrade_name = self.builder_specified_upgrade(priority_level)
                if upgrade_name is not None: return upgrade_name
        return self.builder_random_upgrade()
    
    @require_exit(x=0.99, y=0.01)
    def builder_lab_random_upgrade(self):
        import time, re, numpy as np
        
        try:
            # Open lab upgrade list menu
            if not self._open_builder_upgrade_list(self._click_builder_lab):
                return None
            
            # Locate menu boundaries
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template, "builder_lab")
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                menu = Frame_Handler.crop(frame, menu_left, menu_top, menu_right, menu_bottom)
                # x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)
                
                # Find a valid upgrade
                potential_y_locs = self._get_potential_upgrade_locs(menu)
                if len(potential_y_locs) == 0: return None, None
                potential_y_locs = potential_y_locs / WINDOW_DIMS[1] + menu_top
                # if y_sug is not None: potential_y_locs = potential_y_locs[potential_y_locs > y_sug]
                
                # Determine discounted upgrades
                discounted_upgrades = []
                # discounted_locs = Frame_Handler.locate(self.assets["green_tag"], menu, thresh=0.80, grayscale=False, return_all=True, normalize=False)
                # for x, y in discounted_locs:
                #     if len(potential_y_locs) == 0: break
                #     if x is None or y is None: continue
                #     y_global = y / WINDOW_DIMS[1] + menu_top
                #     min_idx = np.argmin(abs(potential_y_locs - y_global))
                #     if abs(potential_y_locs[min_idx] - y_global) < 0.02:
                #         discounted_upgrades.append(potential_y_locs[min_idx])
                #         potential_y_locs = np.delete(potential_y_locs, min_idx)

                # Choose an upgrade
                if len(discounted_upgrades) > 0:
                    return menu_center, np.random.choice(discounted_upgrades)
                return menu_center, np.random.choice(potential_y_locs)
            
            x_upgrade, y_upgrade = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            if x_upgrade is None or y_upgrade is None: return None
            
            # Get upgrade name
            section = Frame_Handler.get_frame_section(menu_left, y_upgrade - 0.025, menu_center, y_upgrade + 0.025, high_contrast=True)
            upgrade_name = spell_check(re.sub(r"\s*x\d+$", "", OCR_Handler.get_text(section)[0].lower()), "troops", phrase_level=True)
            
            # Select upgrade
            Input_Handler.click(x_upgrade, y_upgrade)
            
            # Click confirm button
            if not self._click_builder_confirm(upgrade_name=upgrade_name, currencies=("builder_elixir",)): return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.builder_lab_random_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def builder_lab_specified_upgrade(self, upgrade_text):
        import time, numpy as np
        
        try:
            # Render templates
            if type(upgrade_text) == str: upgrade_text = [upgrade_text]
            if len(upgrade_text) == 0: return None
            templates = self._get_upgrade_templates(upgrade_text, include_new=True)
            combined = list(zip(templates, upgrade_text))
            np.random.shuffle(combined)
            templates, upgrade_text = zip(*combined)
            
            # Open lab upgrade list menu
            if not self._open_builder_upgrade_list(self._click_builder_lab):
                return None
            
            # Find suggested upgrades label
            sug_template = self._get_suggested_upgrade_template()
            x_sug, y_sug = self._locate_upgrade_heading(sug_template, "builder_lab")
            if x_sug is None or y_sug is None: return None
            frame = Frame_Handler.get_frame(grayscale=False, use_cached=True)
            menu, menu_left, menu_top, menu_right, menu_bottom = self._get_upgrade_menu(frame, return_bounds=True)
            menu_center = (menu_left + menu_right) / 2

            # Move ongoing upgrades out of view
            if configs.START_FROM_MENU_TOP:
                Input_Handler.swipe_up(x=menu_center, y1=y_sug, y2=menu_top, duration=0, hold_end_time=100)
            else:
                self._scroll_to_menu_bottom(menu_left, menu_right, menu_top, menu_bottom)
            
            # Find upgrade text
            def locate_upgrade():
                frame = Frame_Handler.get_frame(grayscale=False)
                x_sug, y_sug = Frame_Handler.locate(sug_template, frame, thresh=0.70, grayscale=True, prefilter=True)
                xys = Frame_Handler.batch_locate(templates, frame, thresh=0.80, ref="lc", grayscale=True)
                non_discounted_upgrades = []
                for (x, y), name in zip(xys, upgrade_text):
                    if (
                        x is not None and y is not None
                        and (y_sug is None or (y_sug is not None and y > y_sug))
                        and y + 0.025 < menu_bottom
                    ):
                        section = Frame_Handler.crop(frame, menu_left, y, menu_right, y+0.025)
                        sufficient_resources = self._get_sufficient_resources(section)
                        if sufficient_resources:
                            non_discounted_upgrades.append((x, y, name))
                            continue
                            
                            # Or if it is aligned to green discount tag
                            tag_x, tag_y = Frame_Handler.locate(self.assets["green_tag"], section, thresh=0.80, grayscale=False, ref="rc", normalize=False)
                            if tag_x is not None and tag_y is not None and abs(x - (menu_left + tag_x/WINDOW_DIMS[1])) < 0.02:
                                return x, y, name # Prioritize discounted upgrades

                if len(non_discounted_upgrades) > 0:
                    return non_discounted_upgrades[0]
                return None, None, None
            
            x, y, upgrade_name = self._scroll_locate_upgrade(
                locate_upgrade,
                menu_left,
                menu_right,
                menu_top,
                menu_bottom,
                dir="down" if configs.START_FROM_MENU_TOP else "up",
            )
            
            if x is None or y is None: return None
            Input_Handler.click(x, y)
            
            # Find confirm button
            if not self._click_builder_confirm(upgrade_name=upgrade_name, currencies=("builder_elixir",)): return None
            time.sleep(0.5)
            return upgrade_name
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("Upgrader.builder_lab_specified_upgrade:")
            return None
    
    @require_exit(x=0.99, y=0.01)
    def builder_lab_upgrade(self):
        if not Task_Handler.excluded("builder_lab_priority"):
            for priority_level in configs.BUILDER_LAB_UPGRADE_PRIORITY:
                upgrade_name = self.builder_lab_specified_upgrade(priority_level)
                if upgrade_name is not None: return upgrade_name
        return self.builder_lab_random_upgrade()
    
    # ============================================================
    # 📡 Upgrade Monitoring
    # ============================================================
    
    def _prioritize_full_gold_wall(self):
        """Give a full Gold store one wall attempt before assigning builders."""
        import time
        from home_resources import read_home_resource_state
        from recovery import verify_village

        if not getattr(configs, "PRIORITIZE_HOME_WALLS_WHEN_GOLD_FULL", False):
            return
        try:
            # Both observations must show our normal Home HUD at capacity.
            # Reuse the existing Gold-only purchase path, including its price
            # and payment-icon checks; Elixir and Wall Rings stay excluded.
            for observation in range(2):
                frame = Frame_Handler.get_frame(grayscale=False)
                if not in_home_base(frame) or not verify_village(frame):
                    logger.info("Full-Gold wall priority skipped: Home village was not verified")
                    return
                if read_home_resource_state(frame)["gold"] is not True:
                    return
                if observation == 0:
                    time.sleep(0.25)
            if self.get_home_builders(1) <= max(0, OPEN_HOME_BUILDERS):
                logger.info("Gold is full but no regular builder is free for a wall; continuing other checks")
                return
            if not running():
                return
            logger.info("Gold storage is full; prioritizing a Gold wall before research and buildings")
            upgraded = self.home_specified_upgrade("Wall")
            # A returned name confirms the click sequence, not a purchase.
            # Never keep spending on the strength of that result alone.
            if upgraded is not None and upgraded.lower() == "wall":
                self._save_wall_diagnostic("full_gold_after_return")
                logger.info("Full-Gold wall request sent; continuing research and building upgrades")
            else:
                logger.info("No affordable Gold wall selected; continuing research and building upgrades")
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception:
            logger.exception("Full-Gold wall check failed; continuing regular upgrades")

    def run_home_base(self, exclude_base=False, exclude_lab=False, exclude_pet=False):
        import time
        
        Input_Handler.zoom(dir="out")
        Input_Handler.swipe_down()

        if not exclude_base:
            self._prioritize_full_gold_wall()

        # Give research its own turn before repeated building or wall scans.
        lab_upgrades_started = []
        allow_walls = exclude_lab
        if not exclude_lab:
            try:
                Frame_Handler.screenshot("home_lab_before_check.png")
                if not self.home_lab_available(1):
                    allow_walls = True
                    logger.info("Home laboratory is busy; no free regular research slot")
                else:
                    logger.info("Home laboratory is idle; checking research before buildings and walls")
                    upgraded = self.home_lab_upgrade()
                    time.sleep(0.5)
                    final_lab_avail = self.home_lab_available(1)
                    if not final_lab_avail:
                        allow_walls = True
                        if upgraded is not None:
                            lab_upgrades_started.append(upgraded.lower())
                            logger.info(f"Confirmed home research started: {upgraded.lower()}")
                        else:
                            logger.info("Home laboratory became busy; no research name was confirmed")
                    elif upgraded is None:
                        logger.info("No affordable eligible home research was confirmed; holding walls to preserve research resources")
                    else:
                        logger.warning(f"Home research confirmation failed for {upgraded}; laboratory is still idle; holding walls")
            except (KeyboardInterrupt, SystemExit): raise
            except Exception:
                logger.exception("Home laboratory check failed; holding walls until the next cycle")
            finally:
                try:
                    Frame_Handler.screenshot("home_lab_after_check.png")
                except (KeyboardInterrupt, SystemExit): raise
                except Exception:
                    logger.warning("Could not save the home laboratory diagnostic frame")
        else:
            logger.info("Home laboratory excluded; retaining the normal wall policy")
        if not Task_Handler.excluded("lab_assistant"):
            self.assign_lab_assistant()
        
        # Building upgrades
        upgrades_started = []
        if not exclude_base:
            counter = 0
            while counter < MAX_UPGRADES_PER_CHECK:
                frame = Frame_Handler.get_frame(grayscale=False)
                if not in_home_base(frame):
                    logger.warning("Home village view changed; ending Home building checks")
                    self._save_upgrade_diagnostic(frame, "home_upgrades_wrong_village.png")
                    break
                counter += 1
                try:
                    initial_builders = self.get_home_builders(1)
                    if initial_builders <= max(0, OPEN_HOME_BUILDERS):
                        logger.info("No regular home builders free; skipping building upgrades")
                        break
                    upgraded = self.home_upgrade(allow_walls=allow_walls)
                    time.sleep(0.5)
                    final_builders = self.get_home_builders(1)
                    if upgraded is not None:
                        upgraded = upgraded.lower()
                        if final_builders < initial_builders:
                            upgrades_started.append(upgraded)
                            logger.info(f"Confirmed home upgrade started: {upgraded}; free builders {initial_builders} -> {final_builders}")
                        elif final_builders == initial_builders and upgraded != "wall":
                            logger.warning(f"No builder change after selecting {upgraded}; ending building checks")
                            break
                        elif upgraded == "wall":
                            self._save_wall_diagnostic("after_return")
                            logger.info("Wall upgrade request sent; ending wall checks for this cycle")
                        if upgraded == "wall": break
                    else:
                        logger.info("No eligible home building upgrade selected; ending building checks")
                        break
                except (KeyboardInterrupt, SystemExit): raise
                except:
                    logger.warning("Encountered an error while attempting to upgrade home base. Retrying...")
        if not Task_Handler.excluded("builder_apprentice"):
            self.assign_builder_apprentice()
        
        # Pet house upgrades
        pet_upgrades_started = []
        try:
            if not exclude_pet and self.pet_house_available(1):
                upgraded = self.pet_house_upgrade()
                time.sleep(0.5)
                final_pet_avail = self.pet_house_available(1)
                if upgraded is not None and not final_pet_avail: pet_upgrades_started.append(upgraded.lower())
        except (KeyboardInterrupt, SystemExit): raise
        except: pass

        for upgrade in upgrades_started + lab_upgrades_started + pet_upgrades_started:
            if upgrade != "wall":
                self._report_confirmed_upgrade(upgrade, "Home")
            send_notification(f"Started upgrading {upgrade}")
    
    def run_builder_base(self, exclude_base=False, exclude_lab=False):
        import time
        
        if not in_builder_base():
            return
        Input_Handler.zoom(dir="out")
        Input_Handler.swipe_down()

        # Building upgrades
        upgrades_started = []
        if not exclude_base:
            counter = 0
            while counter < MAX_UPGRADES_PER_CHECK:
                if not in_builder_base():
                    break
                counter += 1
                try:
                    initial_builders = self.get_builder_builders(1)
                    if initial_builders <= max(0, OPEN_BUILDER_BUILDERS): break
                    upgraded = self.builder_upgrade()
                    time.sleep(0.5)
                    final_builders = self.get_builder_builders(1)
                    if upgraded is not None:
                        upgraded = upgraded.lower()
                        if final_builders < initial_builders: upgrades_started.append(upgraded)
                        elif final_builders == initial_builders and upgraded != "wall": break
                    else: break
                except (KeyboardInterrupt, SystemExit): raise
                except:
                    logger.warning("Encountered an error while attempting to upgrade builder base. Retrying...")
        
        # Lab upgrades
        lab_upgrades_started = []
        try:
            if not exclude_lab and in_builder_base() and self.builder_lab_available(1):
                upgraded = self.builder_lab_upgrade()
                time.sleep(0.5)
                final_lab_avail = self.builder_lab_available(1)
                if upgraded is not None and not final_lab_avail: lab_upgrades_started.append(upgraded.lower())
        except (KeyboardInterrupt, SystemExit): raise
        except:
            logger.warning("Encountered an error while attempting to upgrade builder lab. Retrying...")
        
        for upgrade in upgrades_started + lab_upgrades_started:
            if upgrade != "wall":
                self._report_confirmed_upgrade(upgrade, "Builder")
            send_notification(f"Started upgrading {upgrade}")
