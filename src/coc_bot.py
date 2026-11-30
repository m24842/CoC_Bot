from utils import *
try:
    from configs import *
except:
    from configs_build import *
from upgrader import Upgrader
from attacker import Attacker
import home_resources
import builder_resources
from task_mode import tick as advance_task_mode, next_delay as task_mode_delay
from game_popups import (
    builder_edit_mode_visible,
    cancel_builder_edit_mode,
    dismiss_cosmetics_shop,
    dismiss_recovered_builder_editor_notice,
)

class CoC_Bot:
    def __init__(self):
        self.upgrader = Upgrader()
        self.attacker = Attacker()
    
    @staticmethod
    def _publish_status(status):
        try:
            update_status(status)
        except Exception:
            logger.exception(f"Could not publish worker status {status!r}")

    def _home_attack_resources_available(self):
        """Pause only raids when all three stores are full; keep upgrades running."""
        if not getattr(configs, "PAUSE_HOME_ATTACKS_WHEN_FULL", False):
            return True
        return self._attack_resources_available(
            "Home", ("gold", "elixir", "dark_elixir"),
            home_resources.read_home_resource_state, in_home_base,
        )

    def _builder_attack_resources_available(self):
        """Pause Builder raids when both stores are full; keep upgrades running."""
        if not getattr(configs, "PAUSE_BUILDER_ATTACKS_WHEN_FULL", False):
            return True
        return self._attack_resources_available(
            "Builder", ("gold", "elixir"),
            builder_resources.read_builder_resource_state, in_builder_base,
        )

    def _attack_resources_available(self, village, resources, read_state, correct_location):
        import time
        from recovery import verify_village

        previous = None
        frame = None
        reason = "resource readings did not settle"
        resource_names = [name.replace("_", " ") for name in resources]
        full_names = ", ".join(resource_names[:-1]) + " and " + resource_names[-1]
        prefix = village.lower()
        for _ in range(3):
            frame = Frame_Handler.get_frame(grayscale=False)
            try:
                if not correct_location(frame) or not verify_village(frame):
                    raise ValueError(f"own {village} village was not verified")
                full = read_state(frame)
                if (set(full) != set(resources)
                        or any(type(value) is not bool for value in full.values())):
                    raise ValueError("invalid resource fullness reading")
                if full == previous:
                    if all(full.values()):
                        Frame_Handler.save_frame(frame, f"{prefix}_resources_full.png")
                        logger.info(f"{village} attacks paused: {full_names} are all full; upgrades remain enabled")
                        return False
                    Frame_Handler.save_frame(frame, f"{prefix}_resources_available.png")
                    logger.info(f"{village} resource space available; full stores={full}")
                    return True
                previous = full
            except ValueError as error:
                previous = None
                reason = str(error)
            time.sleep(0.25)
        if frame is not None:
            Frame_Handler.save_frame(frame, f"{prefix}_resources_unverified.png")
        logger.warning(f"{village} attack skipped: resources unverified ({reason}); upgrades remain enabled")
        return False

    @staticmethod
    def _recover_builder_editor():
        from recovery import verify_village

        frame = Frame_Handler.get_frame(grayscale=False)
        if not builder_edit_mode_visible(frame):
            return
        try:
            Frame_Handler.save_frame(frame, "builder_editor_before_cancel.png")
        except Exception as error:
            logger.warning(f"Could not save Builder editor diagnostic: {error}")
        if dismiss_recovered_builder_editor_notice(frame):
            frame = Frame_Handler.get_frame(grayscale=False)
        cancel_builder_edit_mode(frame)
        frame = Frame_Handler.get_frame(grayscale=False)
        if not in_builder_base(frame) or not verify_village(frame):
            try:
                Frame_Handler.save_frame(frame, "builder_editor_after_cancel_unverified.png")
            except Exception as error:
                logger.warning(f"Could not save Builder editor recovery result: {error}")
            raise RuntimeError("Builder Base was not verified after canceling Edit Mode")

    def _run_village_pass(self, heartbeat):
        from recovery import verify_village

        advance_task_mode()
        Task_Handler.get_exclusions()
        exclude_home_base = Task_Handler.excluded("home_base", use_cached=True)
        exclude_home_lab = Task_Handler.excluded("home_lab", use_cached=True)
        exclude_pets = Task_Handler.excluded("pet_house", use_cached=True)
        skip_home_base_upgrades = exclude_home_base and exclude_home_lab and exclude_pets
        exclude_home_attacks = Task_Handler.excluded("home_attacks", use_cached=True)

        exclude_builder_base = Task_Handler.excluded("builder_base", use_cached=True)
        exclude_builder_lab = Task_Handler.excluded("builder_lab", use_cached=True)
        skip_builder_base_upgrades = exclude_builder_base and exclude_builder_lab
        exclude_builder_attacks = Task_Handler.excluded("builder_attacks", use_cached=True)

        heartbeat()
        if not skip_home_base_upgrades or not exclude_home_attacks:
            to_home_base(ref_cache=True)
            if not verify_village():
                return False

        if not skip_home_base_upgrades:
            heartbeat()
            logger.info("Upgrading home base")
            self.upgrader.run_home_base(exclude_home_base, exclude_home_lab, exclude_pets)
        if not exclude_home_attacks:
            heartbeat()
            dismiss_cosmetics_shop()
            to_home_base()
            if self._home_attack_resources_available():
                logger.info("Attacking home base")
                self.attacker.run_home_base(restart=not skip_home_base_upgrades or not skip_builder_base_upgrades)

        heartbeat()
        if not skip_builder_base_upgrades or not exclude_builder_attacks:
            to_builder_base(ref_cache=True)
            if not verify_village():
                return False

        if not skip_builder_base_upgrades:
            heartbeat()
            frame = Frame_Handler.get_frame(grayscale=False)
            if dismiss_cosmetics_shop(frame):
                frame = Frame_Handler.get_frame(grayscale=False)
            if not in_builder_base(frame) or not verify_village(frame):
                raise RuntimeError("Builder village was not verified before opening the Elixir Cart")
            logger.info("Upgrading builder base")
            self.upgrader.collect_builder_attack_elixir()
            self._recover_builder_editor()
            self.upgrader.run_builder_base(exclude_builder_base, exclude_builder_lab)
            self._recover_builder_editor()
        if not exclude_builder_attacks:
            heartbeat()
            if self._builder_attack_resources_available():
                logger.info("Attacking builder base")
                self.attacker.run_builder_base()

        heartbeat()
        to_home_base()
        return verify_village()

    def run(self, heartbeat=lambda: None, *, guard=None):
        import time
        import utils
        from account_checkpoint import MAX_SWITCH_ATTEMPTS, checkpoint_path, load_switch_checkpoint, record_switch_attempt
        from failure_guard import guard_for_instance
        from recovery import configured_villages, identify_village, using_village

        if guard is None:
            guard = guard_for_instance(utils.INSTANCE_ID or configs.DEFAULT_INSTANCE_ID)
        check_interval = 60 * CHECK_INTERVAL
        retry_interval = max(10, check_interval)
        blocked_reported = False
        while True:
            if guard.blocked:
                if not blocked_reported:
                    logger.error(f"Automation stopped for manual review: {guard.reason}")
                    blocked_reported = True
                self._publish_status("safety_stop")
                heartbeat()
                time.sleep(10)
                continue
            started = False
            account_verified = False
            cleanup_attempted = False
            failure_reason = None
            review_required = False
            res = None
            delay = check_interval
            try:
                advance_task_mode()
                heartbeat()
                if not online():
                    time.sleep(1)
                    continue

                if not running():
                    time.sleep(10)
                    continue

                self._publish_status("reconnecting")
                heartbeat()
                profiles = configured_villages()
                checkpoint_file = None
                pending = None
                next_profiles = profiles
                if len(profiles) > 1:
                    checkpoint_file = checkpoint_path(utils.INSTANCE_ID or configs.DEFAULT_INSTANCE_ID)
                    pending = load_switch_checkpoint(checkpoint_file)
                    if pending is not None:
                        if {pending.source, pending.destination} != {profile.name for profile in profiles}:
                            raise RuntimeError("Pending account handoff does not match the configured villages")
                        destination = next(index for index, profile in enumerate(profiles) if profile.name == pending.destination)
                        next_profiles = profiles[destination:]
                started, res = start_coc(detailed=True, startup_profiles=profiles)
                if started:
                    current = identify_village(profiles)
                    if current is None:
                        res = "account_check"
                    elif pending is not None and current.name == pending.source and pending.attempts >= MAX_SWITCH_ATTEMPTS:
                        logger.error(f"Account handoff to {pending.destination} reached its retry limit")
                        res = "account_check"
                    else:
                        account_verified = True
                        self._publish_status("now")
                        for profile in next_profiles:
                            heartbeat()
                            if not running():
                                res = "paused"
                                break
                            if profile != current:
                                from account_switch import switch_village

                                account_verified = False

                                def before_select():
                                    nonlocal pending
                                    pending = record_switch_attempt(checkpoint_file, current.name, profile.name)

                                switch_village(current.name, profile.name, heartbeat=heartbeat, before_select=before_select)
                                if not running():
                                    res = "paused"
                                    break
                                account_verified = True
                                current = profile
                            elif pending is not None:
                                logger.info(f"Resuming the pending {profile.name} pass after handoff")
                            if profile.name:
                                logger.info(f"Checking tasks for {profile.name}")
                            with using_village(profile):
                                account_verified = self._run_village_pass(heartbeat)
                            if not account_verified:
                                res = "account_check"
                                break
                            if pending is not None and profile.name == pending.destination:
                                checkpoint_file.unlink(missing_ok=True)
                                pending = None
                        else:
                            if running():
                                heartbeat()
                                cleanup_attempted = True
                                if getattr(configs, "KEEP_GAME_OPEN_ON_IDLE", False):
                                    logger.info("Village checks completed; leaving Clash open")
                                else:
                                    stop_coc(sleep=configs.SUSPEND_EMULATOR_ON_IDLE)
                                self._publish_status(time.time())
                                res = "complete"
                            else:
                                res = "paused"
                if res == "paused":
                    self._publish_status("paused")
                    delay = 10
                elif res == "account_check":
                    self._publish_status("account_check")
                    delay = retry_interval
                    failure_reason = "The configured village could not be verified"
                elif res == "review_required":
                    review_required = True
                elif res != "complete":
                    self._publish_status("error")
                    delay = retry_interval
                    failure_reason = "The bot cycle could not complete"

            except Exception:
                logger.exception("CoC_Bot.run:")
                self._publish_status("error")
                if started and account_verified and not cleanup_attempted:
                    try:
                        heartbeat()
                        stop_coc()
                    except Exception:
                        logger.exception("Could not stop CoC after a failed cycle")
                delay = retry_interval
                failure_reason = "The bot cycle raised an error"

            try:
                if review_required:
                    guard.require_review("An unrecognized startup screen requires manual review")
                elif failure_reason:
                    guard.record_failure(failure_reason)
                    delay = max(60, retry_interval) * (2 ** min(max(0, guard.failures - 1), 3))
                elif res == "complete":
                    guard.record_success()
                if guard.blocked:
                    self._publish_status("safety_stop")
            except Exception:
                logger.exception("Could not persist the automation safety state; stopping")
                self._publish_status("safety_stop")
                raise SystemExit(78)

            heartbeat()
            # A temporary attack plan must never shorten failure backoff.
            time.sleep(delay if failure_reason or review_required or guard.blocked else task_mode_delay(delay))
