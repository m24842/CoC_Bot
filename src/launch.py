try:
    from configs import *
except:
    from configs_build import *

def gui_disable_sleep():
    import time, utils
    utils.disable_sleep()
    while True: time.sleep(1)

def launch_proc(args, progress=None):
    from time import monotonic
    from log import enable_logging, logger
    from utils import parse_args, init_instance
    from coc_bot import CoC_Bot
    from failure_guard import guard_for_instance
    
    parse_args(args.debug, args.id, args.gui, args.gui_port)
    enable_logging(args.id)
    guard = guard_for_instance(args.id or DEFAULT_INSTANCE_ID)
    if guard.blocked:
        logger.error(f"Automation stopped before emulator initialization: {guard.reason}")
        raise SystemExit(78)
    init_instance(args.id)
    bot = CoC_Bot()

    def heartbeat():
        if progress is not None:
            progress.value = monotonic()

    bot.run(heartbeat=heartbeat, guard=guard)

def cmd_launch(args):
    if DISABLE_DEVICE_SLEEP: utils.disable_sleep()
    launch_proc(args)

def gui_launch(args):
    from multiprocessing import Process, Value
    from gui import init_gui, get_gui
    from copy import deepcopy
    from time import monotonic
    import sys
    import requests
    import utils
    from failure_guard import guard_for_instance
    from log import enable_logging, logger
    
    workers = {}
    enabled = set()
    recovery = {}
    retry_at = {}
    waiting = set()
    halted = set()
    pipe = init_gui(args.id, port=args.gui_port)
    args.gui_port = get_gui().server_port
    api = f"http://127.0.0.1:{args.gui_port}"
    auto_recover = (sys.platform == "win32" and EMULATOR_TYPE == "bluestacks"
                    and getattr(utils.configs, "AUTO_RECOVER_BLUESTACKS", False))
    if auto_recover:
        from emulator_recovery import BlueStacksRecovery
        enable_logging("recovery")

    def show_status(instance_id, status):
        try:
            requests.post(f"{api}/instances/{instance_id}/status", json={"status": status}, timeout=2)
        except requests.RequestException:
            pass

    def scheduled_to_run(instance_id):
        try:
            response = requests.get(f"{api}/instances/{instance_id}/running", timeout=2)
            return response.ok and response.json().get("running", False)
        except (requests.RequestException, ValueError):
            return False

    def may_start(instance_id):
        return scheduled_to_run(instance_id) and not pipe.poll(0)

    def start_worker(instance_id):
        worker_args = deepcopy(args)
        worker_args.id = instance_id
        progress = Value("d", monotonic(), lock=False)
        process = Process(target=launch_proc, args=(worker_args, progress), daemon=True)
        process.start()
        workers[instance_id] = process, progress
        waiting.discard(instance_id)
        logger.info(f"Started bot worker for {instance_id} (PID {process.pid})")

    def stop_worker(instance_id):
        worker = workers.pop(instance_id, None)
        if worker is None:
            return
        process, _ = worker
        if process.is_alive():
            process.terminate()
            process.join(5)
            if process.is_alive():
                process.kill()
        process.join()
        process.close()

    def halt_for_review(instance_id, reason):
        stop_worker(instance_id)
        halted.add(instance_id)
        waiting.discard(instance_id)
        logger.error(f"Automation for {instance_id} stopped for manual review: {reason}")
        show_status(instance_id, "safety_stop")
        try:
            requests.post(f"{api}/instances/{instance_id}/activity",
                          json={"task": "Stopped for review", "pause_reason": reason}, timeout=2)
        except requests.RequestException:
            pass
    
    sleep_proc = None
    if DISABLE_DEVICE_SLEEP:
        sleep_proc = Process(target=gui_disable_sleep, daemon=True)
        sleep_proc.start()

    if args.id is not None:
        enabled.add(args.id)
    try:
        while True:
            if pipe.poll(2):
                data = pipe.recv()
                if data == -1:
                    raise SystemExit
                action, instance_id = data.get("action"), data.get("id")
                if instance_id not in INSTANCE_IDS:
                    continue
                if action == "start":
                    enabled.add(instance_id)
                    try:
                        guard_for_instance(instance_id).reset()
                    except Exception:
                        halt_for_review(instance_id, "Could not reset the safety state")
                        continue
                    halted.discard(instance_id)
                    retry_at.pop(instance_id, None)
                elif action == "stop":
                    enabled.discard(instance_id)
                    stop_worker(instance_id)
                    waiting.discard(instance_id)
                    recovery.pop(instance_id, None)
                    retry_at.pop(instance_id, None)
                    halted.discard(instance_id)
                continue

            for instance_id in sorted(enabled):
                if instance_id in halted:
                    continue
                guard = guard_for_instance(instance_id)
                if guard.blocked:
                    halt_for_review(instance_id, guard.reason)
                    continue
                now = monotonic()
                if now < retry_at.get(instance_id, 0):
                    continue
                try:
                    if auto_recover and instance_id not in recovery:
                        recovery[instance_id] = BlueStacksRecovery(instance_id, utils.configs)
                    emulator = recovery.get(instance_id)
                    worker = workers.get(instance_id)
                    if worker is not None:
                        process, progress = worker
                        if not process.is_alive():
                            if process.exitcode == 78:
                                halt_for_review(instance_id, "The worker could not persist its safety state")
                                continue
                            logger.warning(f"Bot worker for {instance_id} exited ({process.exitcode})")
                        elif emulator is not None and emulator.connection_lost():
                            logger.warning(f"BlueStacks connection lost for {instance_id}")
                        elif now - progress.value > max(720, 60 * CHECK_INTERVAL + 120):
                            logger.warning(f"Bot worker for {instance_id} stopped making progress")
                        else:
                            continue
                        stop_worker(instance_id)
                        if guard.record_failure("A worker exited, disconnected, or stopped making progress"):
                            halt_for_review(instance_id, guard.reason)
                            continue
                        show_status(instance_id, "reconnecting")
                        waiting.add(instance_id)
                        retry_at[instance_id] = now + 30 * (2 ** min(guard.failures - 1, 3))
                        continue

                    if not may_start(instance_id):
                        continue
                    if instance_id not in waiting:
                        show_status(instance_id, "reconnecting")
                        waiting.add(instance_id)
                    if emulator is not None and not emulator.ready(
                        lambda: may_start(instance_id),
                        before_recovery=lambda: not guard.record_failure("The emulator required a recovery attempt"),
                    ):
                        retry_at[instance_id] = now + 5
                        continue
                    # Give queued Stop and GUI-close messages priority over a relaunch.
                    if may_start(instance_id):
                        start_worker(instance_id)
                except Exception as error:
                    logger.error(f"Recovery for {instance_id}: {error}")
                    try:
                        blocked = guard.record_failure("The worker supervisor encountered an error")
                    except Exception:
                        halt_for_review(instance_id, "Could not persist the safety state")
                        continue
                    if blocked:
                        halt_for_review(instance_id, guard.reason)
                        continue
                    show_status(instance_id, "error")
                    waiting.discard(instance_id)
                    retry_at[instance_id] = now + 30
    except (EOFError, KeyboardInterrupt, SystemExit):
        pass
    finally:
        for instance_id in list(workers):
            stop_worker(instance_id)
        if sleep_proc is not None:
            sleep_proc.terminate()
            sleep_proc.join()
        pipe.close()
        get_gui().stop()

def launch():
    import utils
    args = utils.parse_args()
    if args.gui: gui_launch(args)
    else: cmd_launch(args)
