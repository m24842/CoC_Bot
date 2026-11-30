from utils import *
from builder_loot import runtime_snapshot, runtime_credit_record
from failure_guard import AutomationFailure
try:
    import configs
    from configs import *
except:
    import configs_build as configs
    from configs_build import *

class Attacker:
    def __init__(self):
        self.assets = Asset_Manager.attacker_assets
        self.misc_assets = Asset_Manager.misc_assets

    # ============================================================
    # 📱 Screen Interaction
    # ============================================================
    
    def _click_okay(self, timeout=5):
        return click_with_timeout(
            lambda: Frame_Handler.locate(self.assets["okay"], thresh=0.9),
            timeout=timeout,
        )
    
    def _click_surrender(self, timeout=5):
        return click_with_timeout(
            lambda: Frame_Handler.locate(self.assets["surrender"], thresh=0.9),
            timeout=timeout
        )
    
    def _click_end_battle(self, timeout=5):
        return click_with_timeout(
            lambda: Frame_Handler.locate(self.assets["end_battle"], thresh=0.9),
            timeout=timeout
        )
    
    def _click_return_home(self, timeout=5):
        return click_with_timeout(
            lambda: Frame_Handler.locate(self.assets["return_home"], thresh=0.9),
            timeout=timeout
        )

    def start_normal_attack(self, timeout=60):
        import time, numpy as np
        from game_popups import dismiss_league_placement
        from recovery import verify_village

        def confirmed_home():
            frame = Frame_Handler.get_frame(grayscale=False)
            return in_home_base(frame) and verify_village(frame)

        dismiss_league_placement()
        if not confirmed_home():
            logger.warning("Home Village was not verified before opening Battle")
            return False

        Frame_Handler.screenshot("home_raid_before_search.png")

        # Find a match
        find_a_match_temp = render_text("Find a Match", "SupercellMagic", 29)
        battle_temp = render_text("Battle", "SupercellMagic", 37)
        def locate_find_a_match():
            frame = Frame_Handler.get_frame(grayscale=True, high_contrast=True)
            bx, by = Frame_Handler.locate(battle_temp, frame, thresh=0.9)
            if bx is None or by is None: return None, None
            xys = Frame_Handler.locate(find_a_match_temp, frame, thresh=0.9, return_all=True)
            if xys == [[None, None]]: return None, None
            xys = np.array(xys)
            dists = abs(xys[:, 0] - bx)
            if min(dists) > 0.01: return None, None
            x, y = xys[np.argmin(dists)]
            if x is None or y is None: return None, None
            return x, y
        for attempt in range(2):
            Input_Handler.click(0.07, 0.9)
            if click_with_timeout(locate_find_a_match, timeout=5):
                break
            if attempt == 1 or not dismiss_league_placement() or not confirmed_home():
                logger.error("Failed to click find a match button")
                return False
            logger.info("Retrying Home matchmaking after closing the League placement notice")

        # Confirm attack
        if not click_with_timeout(
            lambda: Frame_Handler.locate(self.assets["confirm_attack"], thresh=0.9),
            timeout=5
        ):
            logger.error("Failed to confirm attack")
            return False

        # Wait until "end battle" button is found
        start_time = time.time()
        while time.time() - start_time < timeout:
            x, y = Frame_Handler.locate(self.assets["end_battle"], thresh=0.9)
            if x is not None and y is not None: return True
            time.sleep(0.1)
        logger.error(f"Home raid scouting screen was not recognized within {timeout}s")
        return False
    
    def _builder_attack_snapshot(self, filename):
        try:
            Frame_Handler.screenshot(filename)
        except Exception as error:
            logger.warning(f"Builder raid diagnostic screenshot {filename} failed: {error}")

    def start_builder_attack(self, timeout=60):
        import time

        logger.info("Builder raid search starting")
        self._builder_attack_snapshot("builder_raid_before_search.png")
        
        # Click attack
        Input_Handler.click(0.07, 0.9)
        
        # Find a match
        best_find_confidence = 0.0
        def locate_find_now():
            nonlocal best_find_confidence
            x, y, confidence = Frame_Handler.locate(self.assets["find_now"], thresh=0.9, return_confidence=True)
            best_find_confidence = max(best_find_confidence, float(confidence))
            return x, y
        if not click_with_timeout(locate_find_now, timeout=5):
            logger.warning(f"Builder Find Now button was not recognized within 5s; best confidence={best_find_confidence:.3f}")
            self._builder_attack_snapshot("builder_raid_find_now_failed.png")
            return False
        logger.info(f"Builder Find Now button clicked; best confidence={best_find_confidence:.3f}")
        self._builder_attack_snapshot("builder_raid_after_find.png")
        
        # Wait until "battle starts in" text is found
        start_time = time.time()
        best_scout_confidence = 0.0
        while time.time() - start_time < timeout:
            section = Frame_Handler.get_frame_section(0, 0, 1, 0.1, grayscale=True, high_contrast=True, thresh=150)
            x, y, confidence = Frame_Handler.locate(self.assets["battle_starts_in"], section, thresh=0.9, return_confidence=True)
            best_scout_confidence = max(best_scout_confidence, float(confidence))
            if x is None or y is None:
                # Bright buildings behind the centered countdown can obscure the
                # text at the normal cutoff. Recheck the same frame's center.
                section = Frame_Handler.get_frame_section(0.4, 0, 0.6, 0.1, grayscale=True, high_contrast=True, thresh=195, use_cached=True)
                x, y, confidence = Frame_Handler.locate(self.assets["battle_starts_in"], section, thresh=0.9, return_confidence=True)
                best_scout_confidence = max(best_scout_confidence, float(confidence))
            if x is not None and y is not None:
                logger.info(f"Builder scouting countdown recognized; confidence={confidence:.3f}")
                self._builder_attack_snapshot("builder_raid_scout.png")
                return True
            time.sleep(0.1)
        logger.warning(f"Builder scouting countdown was not recognized within {timeout}s; best confidence={best_scout_confidence:.3f}")
        self._builder_attack_snapshot("builder_raid_scout_timeout.png")
        return False
    
    def detect_troop_positions(self, frame, clip_left=0.0, clip_right=1.0, type_gaps_seen=0, return_boundaries=False, return_types=False, return_counts=False):
        import cv2, scipy, numpy as np

        def empty_detection():
            centers = np.array([])
            if not return_boundaries and not return_types:
                return centers
            output = [centers]
            if return_boundaries: output.append([])
            if return_types: output.append([])
            if return_counts: output.append([])
            output.append(type_gaps_seen)
            return output
        
        # Look for vertical card edges
        assert len(frame.shape) == 3 and frame.shape[2] == 3
        frame_color = frame.copy()
        frame_gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
        orig_h, orig_w = frame_gray.shape
        frame_color = frame_color[:, max(0, int(orig_w*clip_left)-10):min(orig_w, int(orig_w*clip_right)+10)]
        frame_gray = frame_gray[:, max(0, int(orig_w*clip_left)-10):min(orig_w, int(orig_w*clip_right)+10)]
        if frame_gray.size == 0:
            return empty_detection()
        frame_gray = cv2.equalizeHist(frame_gray)
        edges = cv2.convertScaleAbs(np.abs(cv2.Sobel(frame_gray, cv2.CV_64F, 1, 0, ksize=3)))
        profile = np.sum(edges, axis=0)
        span = profile.max() - profile.min()
        if span == 0:
            return empty_detection()
        profile = (profile - profile.min()) / span
        peaks = scipy.signal.find_peaks(profile, height=0.8, distance=10)[0]
        if len(peaks) < 2:
            return empty_detection()
        peaks_norm =  peaks / orig_w + clip_left
        
        # Compute distances between edges and discretize
        dists = np.diff(peaks_norm)
        dist_categories = np.array([0.007, 0.015, 0.068]) # normal gap, type change gap, card width
        tol = 0.01
        diffs = np.abs(dists[:, None] - dist_categories)
        closest_idx = np.argmin(diffs, axis=1)
        closest_dist = diffs[np.arange(len(dists)), closest_idx]
        dists_discrete = dist_categories[closest_idx]
        dists_discrete[closest_dist > tol] = np.nan
        
        # Remove partially visible card edges
        full_cards = np.flatnonzero(dists_discrete == dist_categories[2])
        if len(full_cards) == 0:
            return empty_detection()
        remove_left, remove_right = full_cards[0], full_cards[-1]
        peaks = peaks[remove_left:remove_right+2]
        peaks_norm = peaks_norm[remove_left:remove_right+2]
        dists_discrete = dists_discrete[remove_left:remove_right+1]
        
        if len(peaks) % 2:
            logger.warning("Uneven troop slot edges; refusing uncertain deployment")
            return empty_detection()
        
        # Convert edge distances to card locations
        card_types = []
        card_centers = []
        card_boundaries = []
        card_counts = []
        for i in range(0, len(peaks_norm), 2):
            x = (peaks_norm[i] + peaks_norm[i+1]) / 2
            card_centers.append(x)
            card_boundaries.extend([peaks_norm[i], peaks_norm[i+1]])
            prev_gap = dists_discrete[i-1] if i-1 > 0 else dist_categories[0]
            next_gap = dists_discrete[i+1] if i+1 < len(dists_discrete) else dist_categories[0]
            if prev_gap == dist_categories[1]: type_gaps_seen += 1
            
            # Figure out whether card is a normal troop, clan troop, or hero
            card_section = frame_color[:, peaks[i]:peaks[i+1]]
            card_section_gray = frame_gray[:, peaks[i]:peaks[i+1]]
            h, w = card_section_gray.shape[:2]
            card_texture = cv2.Canny(card_section_gray, 50, 150) / 255
            x_asset = render_text("x", "SupercellMagic", 25)
            x_h, x_w = x_asset.shape[:2]
            x_sign_loc = Frame_Handler.locate(x_asset, card_section_gray, grayscale=True, thresh=0.75, ref="lc")
            if x_sign_loc[0] is not None and x_sign_loc[1] is not None: # Only troops, clan troops, or spells have multiplicity
                # Event backup troops have a crate badge and a full troop stack.
                # They need sustained deployment, unlike the single Clan Castle tap.
                badge = self.assets.get("backup_troop_badge")
                if badge is not None:
                    badge_region = card_section[:int(h * 0.35), :int(w * 0.45)]
                    bx, by = Frame_Handler.locate(badge, badge_region, grayscale=False, thresh=0.92)
                    if bx is not None and by is not None:
                        card_types.append("backup")
                        card_counts.append(-1)
                        continue
                count_section = card_section_gray[:int(h*x_sign_loc[1]+0.5*x_h)+1, int(w*x_sign_loc[0]+x_w)-1:]
                number_locs = Frame_Handler.batch_locate([render_text(str(n), "SupercellMagic", 25) for n in range(0, 12)], frame=count_section, grayscale=True, thresh=0.8, ref="cc")
                
                count = 1
                for i in reversed(range(0, 12)):
                    loc = number_locs[i]
                    if loc[0] is not None and loc[1] is not None:
                        count = i
                        break
                
                # Clan troops either have a clan badge rather than a smooth background
                # or will have wider card edge gaps compared to typical troops
                if max(card_texture[int(h*x_sign_loc[1])-10:int(h*x_sign_loc[1])+10, :int(w*x_sign_loc[0]-1)].mean(1)) > 0.1:
                    card_type = "clan"
                    card_counts.append(1)
                elif prev_gap == dist_categories[1] and next_gap == dist_categories[1]:
                    card_type = "clan"
                    card_counts.append(1)
                elif type_gaps_seen > 0:
                    card_type = "spell"
                    card_counts.append(count)
                else:
                    card_type = "troop"
                    card_counts.append(-1)
            else:
                card_section_border = card_section.copy()
                card_section_border[int(h*0.1):int(h*0.9), int(w*0.1):int(w*0.9)] = 0
                mask = filter_color((68, 202, 222), card_section_border, tol=100, return_mask=True)[1]
                blue_pct = mask.mean()
                # Siege machines have a blue border and no troop count.
                if blue_pct > 0.1:
                    card_type = "siege"
                    card_counts.append(1)
                else:
                    card_type = "hero"
                    card_counts.append(1)
            card_types.append(card_type)

        card_centers = np.array(card_centers)
        
        if not return_boundaries and not return_types: return card_centers
        
        output = [card_centers]
        if return_boundaries: output.append(card_boundaries)
        if return_types: output.append(card_types)
        if return_counts: output.append(card_counts)
        output.append(type_gaps_seen)
        return output
    
    def deploy_troops(self, card_centers, available_slots=None, card_types=None, card_counts=None):
        import time, numpy as np
        
        def card_gray(card_center):
            section = Frame_Handler.get_frame_section(card_center-0.01, 0.89, card_center+0.01, 0.91, grayscale=False)
            return np.all(section[:, :, 0] == section[:, :, 1]) and np.all(section[:, :, 1] == section[:, :, 2])
        
        if available_slots is None: available_slots = [1] * len(card_centers)
        if card_types is None: card_types = [None] * len(card_centers)
        if card_counts is None: card_counts = [0] * len(card_centers)
        
        # Start holding deploy position w/ additional touch pointer
        Input_Handler.down(0.5, 0.8, pointer=1)
        
        try:
            for i in range(len(card_centers)):
                if available_slots[i]:
                    # Select slot
                    Input_Handler.click(card_centers[i], 0.9)

                    # Deploy selected slot
                    if card_types[i] in ("hero", "clan", "siege"):
                        Input_Handler.click(0.5, 0.8)
                    elif card_types[i] == "backup":
                        self._deploy_backup_troops(card_centers[i])
                    elif card_types[i] == "troop":
                        Input_Handler.down(0.5, 0.8, pointer=0)
                        try:
                            end_time = time.monotonic() + TROOP_DEPLOY_TIME
                            while time.monotonic() < end_time and not card_gray(card_centers[i]): time.sleep(0.01)
                        finally:
                            Input_Handler.up(pointer=0)
                    elif card_types[i] == "spell":
                        n = card_counts[i]
                        rxs = np.random.uniform(0.35, 0.65, n)
                        rys = np.random.uniform(0.45, 0.55, n)
                        for coord in zip(rxs, rys):
                            Input_Handler.click(*coord)
                    else:
                        Input_Handler.click(0.5, 0.8, n=max(0, card_counts[i]))
        finally:
            # Release additional pointer even if frame capture/deployment fails.
            Input_Handler.up(pointer=1)
        
        # Unselect last card
        Input_Handler.click(0.01, 0.9)

    def _deploy_backup_troops(self, center, timeout=12):
        import time

        deadline = time.monotonic() + timeout
        try:
            Input_Handler.down(0.5, 0.8, pointer=0)
            while time.monotonic() < deadline:
                frame = Frame_Handler.get_frame(grayscale=False)
                if self._home_card_gray_fraction(frame, center) >= 0.95:
                    logger.info(f"Backup troop stack depleted at x={center:.4f}")
                    return True
                time.sleep(0.1)
        finally:
            Input_Handler.up(pointer=0)
        logger.warning(f"Backup troop stack still active after {timeout}s at x={center:.4f}")
        return False
    
    @staticmethod
    def _home_card_gray_fraction(frame, center):
        import numpy as np

        portrait = Frame_Handler.crop(frame, max(0, center - 0.02), 0.90, min(1, center + 0.02), 0.975)
        if portrait.size == 0 or portrait.ndim != 3 or portrait.shape[2] != 3:
            raise ValueError("Invalid home troop-card portrait")
        portrait = portrait.astype(np.int16)
        return float(((portrait.max(axis=2) - portrait.min(axis=2)) < 10).mean())

    @classmethod
    def _home_troop_card_depleted(cls, before, after, center):
        return cls._home_card_gray_fraction(before, center) < 0.80 and cls._home_card_gray_fraction(after, center) >= 0.95

    def _prepare_home_deployment(self):
        import time

        for _ in range(2):
            Input_Handler.zoom(dir="out")
        # Pan the village upward at screen center, away from edge controls.
        Input_Handler.swipe(x1=0.5, y1=0.55, x2=0.5, y2=0.25, duration=400, inter_points=8)
        time.sleep(0.25)
        Frame_Handler.screenshot("home_raid_prepared.png")

    @staticmethod
    def _release_home_pointers():
        for pointer in (0, 1):
            try:
                Input_Handler.up(pointer=pointer)
            except Exception:
                logger.warning(f"Could not release home deployment pointer {pointer}")

    def _confirm_home_troop_deployment(self, center):
        import time

        before = Frame_Handler.get_frame(grayscale=False)
        if self._home_card_gray_fraction(before, center) >= 0.80:
            logger.warning("First eligible home troop card was not visibly active; refusing spells and heroes")
            return False
        for attempt in range(2):
            try:
                Input_Handler.click(center, 0.9)
                Input_Handler.down(0.5, 0.8, pointer=0)
                time.sleep(4.0)
            finally:
                self._release_home_pointers()
            time.sleep(0.5)
            after = Frame_Handler.get_frame(grayscale=False)
            Frame_Handler.save_frame(after, f"home_raid_troop_attempt_{attempt + 1}.png")
            if self._home_troop_card_depleted(before, after, center):
                logger.info(f"Confirmed home troop card depleted at x={center:.4f}; enabling heroes and spells")
                return True
            logger.warning(f"Home troop card did not deplete on attempt {attempt + 1}/2; heroes and spells remain blocked")
            if attempt == 0:
                self._prepare_home_deployment()
        return False

    def _recover_failed_home_deployment(self, reason, restart):
        logger.error(f"Home deployment aborted: {reason}; no heroes or spells requested")
        try:
            Frame_Handler.screenshot("home_raid_deployment_failed.png")
        except Exception:
            logger.warning("Could not save failed home deployment frame")
        if restart:
            start_coc()
        else:
            stop_coc()
        return False

    def _locate_home_raid_return(self, frame):
        import cv2
        from game_popups import home_victory_claim_position

        claim = home_victory_claim_position(frame)
        if claim is not None:
            return claim

        section = Frame_Handler.crop(frame, 0.2, 0.7, 0.8, 1)
        best = (None, None, 0.0)
        for scale in (0.9, 0.95, 1.0, 1.05, 1.1):
            template = cv2.resize(self.assets["return_home"], None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
            x, y, confidence = Frame_Handler.locate(template, frame=section, grayscale=True, thresh=0.90, return_confidence=True)
            if x is not None and y is not None and confidence > best[2]:
                best = (0.2 + x * 0.6, 0.7 + y * 0.3, confidence)
        return best[0], best[1]

    def _wait_for_home_raid_result(self, timeout=240):
        import time
        from game_popups import dismiss_delivered_temporary_reward

        started = time.monotonic()
        consecutive = 0
        while time.monotonic() - started < timeout:
            frame = Frame_Handler.get_frame(grayscale=False)
            x, y = self._locate_home_raid_return(frame)
            consecutive = consecutive + 1 if x is not None and y is not None else 0
            if consecutive >= 2:
                Frame_Handler.save_frame(frame, "home_raid_result.png")
                logger.info("Home raid result captured before returning home")
                from activity_status import report_activity
                from recovery import active_village_name

                account = active_village_name()
                if account:
                    report_activity(account=account, loot={"verified": False, "kind": "Home raid; resource amounts not verified", "village": "Home"})
                Input_Handler.click(x, y)
                home_deadline = time.monotonic() + 30
                while time.monotonic() < home_deadline:
                    frame = Frame_Handler.get_frame(grayscale=False)
                    if in_home_base(frame):
                        Frame_Handler.save_frame(frame, "home_raid_home.png")
                        logger.info("Home raid completed and village restored")
                        return True
                    dismiss_delivered_temporary_reward(frame)
                    time.sleep(1)
                Frame_Handler.save_frame(frame, "home_raid_return_blocked.png")
                logger.error("Raid result captured, but village return was not verified")
                return False
            time.sleep(2)
        Frame_Handler.screenshot("home_raid_result_timeout.png")
        logger.error("Home raid result was not verified before timeout")
        return False

    def complete_normal_attack(self, restart=True, exclude_clan_troops=False):
        import time, numpy as np

        Frame_Handler.screenshot("home_raid_ready.png")
        self._prepare_home_deployment()
        
        type_gaps_seen = 0
        total_slots_seen = 0
        last_card_left = 0.0
        eligible_slots_requested = 0
        troop_deployment_confirmed = False
        
        while total_slots_seen < ATTACK_SLOT_RANGE[1] - ATTACK_SLOT_RANGE[0] + 1:
            frame = Frame_Handler.get_frame_section(0.0, 0.82, 1.0, 1.0, grayscale=False)
            # Find troops to deploy
            card_centers, card_boundaries, card_types, card_counts, type_gaps_seen = self.detect_troop_positions(frame, clip_left=last_card_left, type_gaps_seen=type_gaps_seen, return_boundaries=True, return_types=True, return_counts=True)
            Frame_Handler.save_frame(frame, "home_raid_troopbar.png")
            logger.info(f"Raid cards detected: centers={card_centers.tolist()}, types={card_types}, counts={card_counts}")

            if len(card_centers) == 0: break

            # Exclude clan troops if specified
            available_slots = np.ones_like(card_centers)
            if exclude_clan_troops:
                for i, card_type in enumerate(card_types):
                    if card_type == "clan": available_slots[i] = 0
            
            # Exclude troops outside of specified slot range
            available_slots[:max(0, ATTACK_SLOT_RANGE[0] - total_slots_seen)] = 0
            available_slots[max(0, ATTACK_SLOT_RANGE[1] + 1 - total_slots_seen):] = 0
            eligible_slots_requested += int(np.count_nonzero(available_slots))

            if not troop_deployment_confirmed:
                first_troop = next((i for i, kind in enumerate(card_types) if kind == "troop" and available_slots[i]), None)
                if first_troop is None:
                    return self._recover_failed_home_deployment("no eligible active troop card", restart)
                if not self._confirm_home_troop_deployment(float(card_centers[first_troop])):
                    return self._recover_failed_home_deployment("troop card remained unchanged after bounded preparation retries", restart)
                troop_deployment_confirmed = True
                available_slots[first_troop] = 0
            
            # Deploy troops up until the last one visible
            total_slots_seen += len(card_centers) - 1
            self.deploy_troops(card_centers[:-1], available_slots[:-1], card_types[:-1], card_counts[:-1])
            # Scroll over and look for the new position of the last card
            last_card_frame = frame[:, int(card_boundaries[-2] * frame.shape[1]):int(card_boundaries[-1] * frame.shape[1])]
            Input_Handler.swipe_left(x1=card_centers[-1], x2=0.038, y=0.9, hold_end_time=500)
            time.sleep(0.5)
            frame = Frame_Handler.get_frame_section(0.0, 0.82, 1.0, 1.0, grayscale=False)
            last_card_left = Frame_Handler.locate(last_card_frame, frame, thresh=0.9, grayscale=False, ref="lc")[0]
            # If the card didn't move then there are no more troops so it can be deployed
            if last_card_left is not None and abs(last_card_left - card_boundaries[-2]) < 0.01:
                self.deploy_troops(card_centers[-1:], available_slots[-1:], card_types[-1:], card_counts[-1:])
                break
            elif last_card_left is None:
                break
        
        Frame_Handler.screenshot("home_raid_after_deployment.png")
        if eligible_slots_requested == 0:
            return self._recover_failed_home_deployment("no eligible troop cards detected", restart)
        logger.info(f"Deployment requested for {eligible_slots_requested} eligible slots; waiting for the result")
        return self._wait_for_home_raid_result()
    
    def complete_builder_attack(self, restart=True):
        import numpy as np

        self._builder_attack_snapshot("builder_raid_before_deployment.png")
        
        Input_Handler.zoom(dir="out")
        Input_Handler.swipe_up(y1=0.5)
        
        card_centers = np.linspace(0.1, 0.9, 11)
        logger.info("Builder deployment starting: 11 fixed card positions, 4 taps requested per position")
        self.deploy_troops(card_centers, card_counts=[4]*len(card_centers))
        self._builder_attack_snapshot("builder_raid_after_deployment.png")
        logger.info("Builder deployment requests sent; battle result and loot remain unverified before recovery")
        
        # Close and reopen CoC to auto complete battle
        if restart:
            logger.info("Builder routine is restarting CoC after deployment")
            if not start_coc():
                raise AutomationFailure("Builder raid recovery did not verify the village")
        else:
            logger.info("Builder routine is stopping CoC after deployment")
            stop_coc()
        self._builder_attack_snapshot("builder_raid_after_recovery.png")
        after = runtime_snapshot("attack_after") if restart else None
        runtime_credit_record("builder_attack_credit", getattr(self, "_builder_credit_before", None), after)
        return True
    
    # ============================================================
    # ⚔️ Attack Management
    # ============================================================

    @require_exit()
    def run_home_base(self, timeout=10, restart=True, search_timeout=45):
        import time
        import home_loot
        
        try:
            # Make sure in home base
            start_time = time.time()
            while time.time() - start_time < timeout:
                if in_home_base(): break
            if time.time() - start_time >= timeout:
                logger.error("Not in home base. Aborting home attack.")
                raise AutomationFailure("Home village was not verified before attacking")
            
            # Complete an attack
            credit_before = home_loot.runtime_snapshot("attack_before")
            if self.start_normal_attack(search_timeout):
                logger.info("Home raid matchmaking succeeded")
                if self.complete_normal_attack(restart=restart, exclude_clan_troops=EXCLUDE_CLAN_TROOPS) is False:
                    raise AutomationFailure("Home raid did not produce a verified result")
                home_loot.runtime_credit_record(credit_before, home_loot.runtime_snapshot("attack_after"))
                return True
            else:
                logger.warning(f"Home raid search/scouting failed before deployment (scouting allowance {search_timeout}s); capturing the screen without further input")
                try:
                    Frame_Handler.screenshot("home_raid_search_failed_before_reset.png")
                except Exception:
                    logger.warning("Could not save the home raid search-failure diagnostic frame")
                raise AutomationFailure("Home raid search/scouting was not verified")
        
        except AutomationFailure:
            raise
        except Exception as error:
            logger.exception("Error in run_home_base():")
            raise AutomationFailure("Home raid failed; check the current screen") from error
        finally:
            self._release_home_pointers()

    @require_exit()
    def run_builder_base(self, timeout=10, restart=True):
        import time
        
        try:
            # Make sure in builder base
            start_time = time.time()
            while time.time() - start_time < timeout:
                if in_builder_base(): break
            if time.time() - start_time >= timeout:
                logger.error("Not in builder base. Aborting builder attack.")
                self._builder_attack_snapshot("builder_raid_wrong_village.png")
                raise AutomationFailure("Builder village was not verified before attacking")
            
            # Complete an attack
            self._builder_credit_before = runtime_snapshot("attack_before")
            if self.start_builder_attack(timeout):
                logger.info("Builder raid matchmaking/scouting succeeded; entering deployment")
                if self.complete_builder_attack(restart=restart) is False:
                    raise AutomationFailure("Builder raid did not complete verified recovery")
                return True
            else:
                logger.warning("Builder raid search/scouting failed; leaving the screen unchanged")
                runtime_credit_record("builder_attack_credit", self._builder_credit_before, None)
                raise AutomationFailure("Builder raid search/scouting was not verified")
        
        except AutomationFailure:
            raise
        except Exception as error:
            logger.exception("Error in run_builder_base():")
            raise AutomationFailure("Builder raid failed; check the current screen") from error
