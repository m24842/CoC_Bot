import sys, collections
from pathlib import Path
from functools import lru_cache
from tempfile import template
from log import logger
try:
    import configs
    from configs import *
except:
    import configs_build as configs
    from configs_build import *

if sys.platform == "win32":
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001

APP_DATA_DIR = Path.home() / ".CoC_Bot"
APP_DATA_DIR.mkdir(exist_ok=True)

if getattr(sys, "frozen", False):
    CACHE_PATH = APP_DATA_DIR / "cache.json"
    DEBUG_DIR = APP_DATA_DIR / "debug"
else:
    CACHE_PATH = Path(__file__).parent / "cache.json"
    DEBUG_DIR = Path(__file__).parent.parent / "debug"

INSTANCE_ID = ADB_ADDRESS = None
TEMP_CACHE = {}

def parse_args(debug=None, id=None, gui=None, gui_port=None):
    import argparse

    def str_bool(value):
        if isinstance(value, bool):
            return value
        if value.lower() in ("true", "1", "yes"):
            return True
        elif value.lower() in ("false", "0", "no"):
            return False
        else:
            raise argparse.ArgumentTypeError(f"Boolean value expected. Got '{value}'.")

    parser = argparse.ArgumentParser()
    parser.add_argument("--debug", action="store_true", default=configs.DEBUG, help="Enable debug mode")
    parser.add_argument("--id", type=str, default=None, help="Instance ID")
    parser.add_argument("--gui", type=str_bool, default=configs.LOCAL_GUI, choices=[True, False], help="Run with GUI")
    parser.add_argument("--gui-port", type=int, default=None, help="GUI port")
    args = parser.parse_args()
    configs.DEBUG = args.debug if debug is None else debug
    configs.LOCAL_GUI = args.gui if gui is None else gui
    TEMP_CACHE["gui_port"] = args.gui_port if gui_port is None else gui_port
    if id is not None:
        assert id in configs.INSTANCE_IDS, f"Invalid instance ID. Must be one of: {configs.INSTANCE_IDS}"
        args.id = id
    elif args.id is None and not configs.LOCAL_GUI:
        args.id = configs.DEFAULT_INSTANCE_ID
    return args

def init_instance(id):
    global INSTANCE_ID, ADB_ADDRESS
    import requests
    
    assert id in configs.INSTANCE_IDS, f"Invalid instance ID. Must be one of: {configs.INSTANCE_IDS}"
    INSTANCE_ID = id
    request_perms()
    ADB_ADDRESS = Emulator_Manager.adb_address
    if configs.AUTO_START_EMULATOR: Emulator_Manager.init()
    if WEB_APP_URL != "":
        if "pythonanywhere.com" in WEB_APP_URL:
            Scheduler.add_job(extend_pythonanywhere_hosting, args=(configs.PA_USERNAME, configs.PA_PASSWORD), trigger="interval", hours=24)
            Scheduler.add_job(get_vocab, trigger="interval", hours=24)
        
        try:
            requests.post(
                f"{WEB_APP_URL}/instances",
                json={"id": id},
                timeout=(10, 20)
            )
        except (KeyboardInterrupt, SystemExit): raise
        except Exception:
            logger.exception("init_instance:")

def disable_sleep():
    import sys, subprocess, ctypes, os, shutil
    
    if sys.platform == "darwin":
        sleep_helper_temp = Path(__file__).parent / "sleep_helper.sh"
        sleep_helper_permanent = APP_DATA_DIR / "sleep_helper.sh"
        shutil.copyfile(sleep_helper_temp, sleep_helper_permanent)
        os.chmod(sleep_helper_permanent, 0o755)
        cmd = f'do shell script "{sleep_helper_permanent} {os.getpid()}" with administrator privileges'
        subprocess.Popen(
            ["osascript", "-e", cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True
        )
    elif sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    else:
        raise Exception("Unsupported OS")
    Exit_Handler.register(enable_sleep)

def enable_sleep():
    import sys, ctypes
    
    if sys.platform == "darwin":
        pass
    elif sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    else:
        raise Exception("Unsupported OS")

def request_perms():
    if sys.platform == "darwin":
        import time, subprocess, ApplicationServices

        def perms_granted():
            script = 'tell application "System Events" to return UI elements enabled'
            try:
                res = subprocess.run(
                    ["osascript", "-e", script],
                    capture_output=True,
                    text=True,
                    check=True
                )
                return res.stdout.strip().lower() == "true"
            except subprocess.SubprocessError:
                return False

        if not perms_granted():
            logger.info("Requesting accessibility permissions...")
            send_perm_status("requesting")

            YELLOW = "\033[93m"
            RED = "\033[91m"
            UNDERLINE = "\033[4m"
            BOLD = "\033[1m"
            DIM = "\033[2m"
            RESET = "\033[0m"
            print(
                f"{BOLD}{RED}***ACTION REQUIRED***{RESET}\n"
                f"CoC Bot needs permission to control your chosen Android emulator.\n\n"
                f"Please grant the necessary permissions in: {BOLD}{UNDERLINE}System Preferences > Security & Privacy > System & App Protection Override{RESET}\n"
                f"(Click the \"+\" button to add permissions for CoC Bot)\n\n"
                f"{BOLD}{YELLOW}NOTE:{RESET} {DIM}If you previously granted permission and are still seeing this message, "
                f"you may need to remove and re-grant permission.{RESET}\n"
                f"{BOLD}{YELLOW}NOTE:{RESET} {DIM}Permissions may be located in Accessibility or elsewhere depending "
                f"on your MacOS version.{RESET}"
            )

            subprocess.run([
                "open",
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
            ])
            ApplicationServices.AXIsProcessTrustedWithOptions({'AXTrustedCheckOptionPrompt': True})
            while not perms_granted(): time.sleep(0.5)
            logger.info("Accessibility permissions granted!")

    elif sys.platform == "win32":
        pass

    send_perm_status("granted")

def send_perm_status(status):
    import requests
    if (gui_port := TEMP_CACHE.get("gui_port")) is not None:
        try:
            requests.post(
                f"http://localhost:{gui_port}/instances/{INSTANCE_ID}/perm_status",
                json={"status": status},
                timeout=(1, 2)
            )
        except (KeyboardInterrupt, SystemExit): raise
        except Exception as e:
            logger.error(f"send_perm_status: {e}") 

def require_exit(x=0.99, y=0.99, n=4, delay=0.1):
    def decorator(func):
        def wrapper(*args, **kwargs):
            result = None
            try: result = func(*args, **kwargs)
            except (KeyboardInterrupt, SystemExit): raise
            except: pass
            Input_Handler.click_exit(x, y, n, delay)
            return result
        return wrapper
    return decorator

def to_system_home():
    ADB_Manager.adbutils_device.shell("input keyevent KEYCODE_HOME")

def file_search(root, target_name, keywords=[]):
    if (cached_path := Cache_Manager.get("file_search", {}).get(target_name, None)) is not None:
        return cached_path
    
    keywords = [kw.lower() for kw in keywords]
    root = Path(root).resolve()
    queue = collections.deque([root])
    visited = set([root.resolve()])
    while queue:
        current_dir = queue.popleft()
        
        try:
            for entries in current_dir.iterdir():
                if entries.is_file() and entries.name == target_name:
                    file_path = str(entries.resolve())
                    Cache_Manager.setdefault("file_search", {})[target_name] = file_path
                    return file_path
                
                if entries.is_dir():
                    real_path = entries.resolve()
                    if real_path not in visited:
                        visited.add(real_path)
                        if any(kw in entries.name.lower() for kw in keywords):
                            queue.appendleft(entries)
                        else:
                            queue.append(entries)
        except (KeyboardInterrupt, SystemExit):
            raise
        except:
            continue
    return None

def online(timeout=1):
    if sys.platform == "darwin":
        try:
            from SystemConfiguration import SCNetworkReachabilityCreateWithName, SCNetworkReachabilityGetFlags
            target = SCNetworkReachabilityCreateWithName(None, b"8.8.8.8")
            flags = SCNetworkReachabilityGetFlags(target, None)[1]
            return bool(flags & 2)
        except Exception:
            return True
    elif sys.platform == "win32":
        try:
            import ctypes
            flags = ctypes.c_ulong()
            return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags), 0))
        except Exception:
            return False
    return True

def running():
    import requests
    
    if WEB_APP_URL == "": return True
    try:
        response = requests.get(
            f"{WEB_APP_URL}/instances/{INSTANCE_ID}/running",
            timeout=(1, 2)
        )
        if response.status_code == 200:
            return response.json().get("running", False)
        return False
    except Exception as e:
        logger.error(f"running: {e}")
        return False

def click_with_timeout(locator_func, timeout=1, interval=0.1):
    import time
    x, y = locator_func()
    start = time.time()
    while (x is None or y is None) and time.time() - start < timeout:
        time.sleep(interval)
        x, y = locator_func()
    if x is not None and y is not None:
        Input_Handler.click(x, y)
        return True
    return False

def chunk_list(target_list, chunk_sizes):
    chunks = []
    start = 0
    for size in chunk_sizes:
        end = start + size
        chunks.append(target_list[start:end])
        start = end
    return chunks

def check_color(color, frame, tol=10):
    import numpy as np
    assert len(frame.shape) == 3 and frame.shape[2] == 3, "Frame must be a color image"
    diff = np.abs(frame - np.array(color).reshape((1, 1, 3))).sum(2) <= tol
    return np.any(diff)

def filter_color(color, frame, tol=10, return_mask=False):
    import numpy as np
    assert len(frame.shape) == 3 and frame.shape[2] == 3, "Frame must be a color image"
    mask = np.abs(frame - np.array(color).reshape((1, 1, 3))).sum(2) <= tol
    frame_filtered = frame.copy()
    frame_filtered[~mask] = [0, 0, 0]
    if return_mask:
        return frame_filtered, mask
    return frame_filtered

def get_vocab():
    from github import Github
    from pathlib import PurePosixPath

    target_dirs = [
        "buildings/builder-base",
        "buildings/home-village",
        "buildings/seasonal-defense",
        "traps/builder-base",
        "traps/home-village",
        "troops",
        "spells",
        "heroes",
        "guardians",
        "pets",
    ]

    g = Github(timeout=5, retry=None)

    try:
        repo = g.get_repo("ClashKingInc/ClashKingAssets")
    except (KeyboardInterrupt, SystemExit): raise
    except:
        return Cache_Manager.get("vocab", {})

    branch = repo.get_branch(repo.default_branch)
    tree = repo.get_git_tree(branch.commit.sha, recursive=True)

    file_structure = [element.path for element in tree.tree]

    parsed_paths = [PurePosixPath(p) for p in file_structure]

    def format_name(file_path):
        return file_path.stem.replace("_", " ").title()

    data = {
        d: [format_name(p) for p in parsed_paths if p.parent == PurePosixPath("assets") / d]
        for d in target_dirs
    }
    
    Cache_Manager["vocab"] = data
    
    return data

def get_vocab_in_categories(categories):
    vocab = Cache_Manager.get("vocab", get_vocab())
    if isinstance(categories, str):
        categories = [categories]
    out = []
    if "all" in categories:
        for cat in vocab: out.extend(vocab[cat])
    else:
        for cat in categories:
            if cat in vocab: out.extend(vocab[cat])
    return out

def spell_check(text, vocab_categories=["all"], phrase_level=False, cutoff=70):
    import re
    from rapidfuzz import process, distance
    
    def spell_scorer(a, b, score_cutoff=0):
        lev = distance.Levenshtein.distance(a, b)
        length_penalty = abs(len(a) - len(b)) * 0.5
        score = 100 - 10 * (lev + length_penalty)
        return score if score >= score_cutoff else 0
    
    vocab = get_vocab_in_categories(vocab_categories)
    for i in range(len(vocab)): vocab[i] = vocab[i].lower()
    
    keys = []
    if phrase_level:
        keys = [text.lower()]
    else:
        keys = re.split(r"[ _]+", text.lower())
        vocab = " ".join(vocab).split()

    results = []
    for key in keys:
        suggestion = key
        if key not in vocab:
            match = process.extractOne(key, vocab, scorer=spell_scorer, score_cutoff=cutoff)
            if match is not None: suggestion = match[0]
        results.append(suggestion)

    return " ".join(results)

def fix_digits(text):
    if type(text) is list:
        return [fix_digits(t) for t in text]
    return text.lower().replace('o', '0').replace('/', '1').replace('i', '1').replace('z', '2').replace('s', '5').replace('b', '6').replace('j', '7').replace('&', '8')

def parse_time(text):
    import re
    if type(text) is list:
        return [parse_time(t) for t in text]
    try:
        text = text.lower().replace(' ', '').replace('-', '')
        units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
        pattern = re.compile(r"(\d+)([dhms])")
        seconds = sum(int(v) * units[u] for v, u in pattern.findall(text))
        return seconds
    except (KeyboardInterrupt, SystemExit): raise
    except: return 0

def to_int_array(*args):
    import numpy as np
    return np.array(list(map(int, args)))

def render_text(text, font, font_size, color=(255, 255, 255)):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    
    @lru_cache(maxsize=32)
    def get_font(font, font_size):
        font_path = Asset_Manager.fonts.get(font)
        return ImageFont.truetype(font_path, font_size)
    
    font = get_font(font, font_size)
    temp = Image.new("RGB", (1, 1))
    bbox = ImageDraw.Draw(temp).textbbox((0, 0), text, font=font)
    w = bbox[2] - bbox[0]
    h = bbox[3] - bbox[1]
    render = Image.new("RGB", (w, h), (0, 0, 0))
    ImageDraw.Draw(render).text((-bbox[0], -bbox[1]), text, font=font, fill=color)
    render = np.array(render)
    return render

def get_telegram_chat_id():
    import requests
    
    telegram_chat_id = Cache_Manager.get("telegram_chat_id", None)
    if telegram_chat_id is not None:
        return telegram_chat_id

    res = requests.get(
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates",
        timeout=(10, 20)
    )
    if res.status_code == 200:
        res = res.json()
        if res["ok"] and len(res["result"]) > 0:
            chat_id = res["result"][-1]["message"]["chat"]["id"]
            Cache_Manager["telegram_chat_id"] = chat_id
            return chat_id

    raise Exception("Failed to get Telegram chat ID. Please send a message to your bot first.")

def send_notification(text):
    import requests
    
    if WEB_APP_URL != "":
        try:
            requests.post(
                f"{WEB_APP_URL}/instances/{INSTANCE_ID}/notify",
                json=text,
                timeout=(1, 2)
            )
        except (KeyboardInterrupt, SystemExit): raise
        except: pass

    if TELEGRAM_BOT_TOKEN != "":
        try:
            telegram_text = f"[{INSTANCE_ID}]\n{text}"
            requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                data={"chat_id": get_telegram_chat_id(),"text": telegram_text},
                timeout=(1, 2)
            )
        except (KeyboardInterrupt, SystemExit): raise
        except: pass

def update_status(status):
    import requests
    
    if WEB_APP_URL != "":
        try:
            requests.post(
                f"{WEB_APP_URL}/instances/{INSTANCE_ID}/status",
                json={"status": status},
                timeout=(1, 2)
            )
        except (KeyboardInterrupt, SystemExit): raise
        except Exception as e:
            logger.error(f"update_status: {e}")
    if (gui_port := TEMP_CACHE.get("gui_port")) is not None:
        try:
            requests.post(
                f"http://localhost:{gui_port}/instances/{INSTANCE_ID}/status",
                json={"status": status},
                timeout=(1, 2)
            )
        except (KeyboardInterrupt, SystemExit): raise
        except Exception as e:
            logger.error(f"update_status: {e}")

def extend_pythonanywhere_hosting(username, password):
    import requests
    
    assert "pythonanywhere.com" in WEB_APP_URL
    base_url = "https://www.pythonanywhere.com"
    login_url = f"{base_url}/login/"
    webapps_url = f"{base_url}/user/{username}/webapps/"
    extend_url = f"{base_url}/user/{username}/webapps/{username}.pythonanywhere.com/extend"
    
    headers = {"Referer": base_url}

    session = requests.Session()
    
    # Login
    session.get(login_url)
    session.post(
        login_url,
        data={
            "csrfmiddlewaretoken": session.cookies.get_dict().get("csrftoken"),
            "auth-username": username,
            "auth-password": password,
            "login_view-current_step": "auth",
        },
        headers=headers,
    )
    assert "Log out" in session.get(base_url).text
    
    # Extend hosting
    session.get(webapps_url)
    res = session.post(
        extend_url,
        headers=headers,
        data={"csrfmiddlewaretoken": session.cookies.get_dict().get("csrftoken")},
    )
    assert res.url == webapps_url

def in_home_base():
    import numpy as np

    # First check for resource colors
    section = Frame_Handler.get_frame_section(0.95, 0.02, 1.0, 0.3, grayscale=False)
    resource_sections = [
        Frame_Handler.crop(section, 0.0, 0.25*i, 1.0, 0.25*(i+1)) for i in range(4)
    ]
    target_colors = [
        (255, 242, 85), # gold
        (255, 73, 255), # elixir
        (63, 48, 66), # dark elixir
        (211, 236, 116), # gems
    ]
    found_all = True
    for sec, color in zip(resource_sections, target_colors):
        diff = abs(sec.astype(int) - np.array(color).reshape((1, 1, 3))).sum(2)
        if min(diff.flatten()) > 10:
            found_all = False
            break
    if found_all: return True

    # Fallback to gold template matching
    return Frame_Handler.locate(
        Asset_Manager.upgrader_assets["home_gold"],
        grayscale=False,
        prefilter=True,
        thresh=0.85
    ) != (None, None)

def to_home_base(ref_cache=False):
    import cv2, time, numpy as np
    
    if ref_cache and TEMP_CACHE.get("location") == "home_base": return
    
    TEMP_CACHE["location"] = "home_base"
    
    if in_home_base(): return
    
    Input_Handler.zoom(dir="out")
    for _ in range(3):
        Input_Handler.swipe_down(duration=0)
    for _ in range(3):
        Input_Handler.swipe_left(duration=0)
    
    scale_templates = []
    for scale in np.arange(0.43, 0.47, 0.01):
        scale_templates.append(cv2.resize(Asset_Manager.misc_assets["boat_icon"], None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST))
    
    for _ in range(5):
        xys = Frame_Handler.batch_locate(scale_templates, grayscale=True, thresh=0.7, ref="cc")
        for x, y in xys:
            if x is None or y is None: continue
            Input_Handler.click(x, y)
            time.sleep(2)
            return

def start_coc(timeout=60, detailed=False):
    import time
    
    try:
        Emulator_Manager.wake()
        if not running():
            if not detailed: return False
            else: return False, "paused"
        to_system_home()
        logger.info("Starting CoC...")

        cont_templates = [render_text("Continue", "SupercellMagic", s, color=(255, 255, 255)) for s in range(25, 35)]

        i = 0
        start = time.time()
        while time.time() - start < timeout:
            if not running():
                if not detailed: return False
                else: return False, "paused"

            ADB_Manager.adbutils_device.shell(f"am start {'-S' if i==0 else ''} -W -n com.supercell.clashofclans/com.supercell.titan.GameApp")
            Input_Handler.click_exit(x=0.99, y=0.01, n=4, delay=0.1)
            
            Frame_Handler.get_frame()
            
            if in_home_base():
                TEMP_CACHE["location"] = "home_base"
                break
            elif in_builder_base():
                TEMP_CACHE["location"] = "builder_base"
                break

            cont_locs = Frame_Handler.batch_locate(cont_templates, grayscale=False, thresh=0.7, prefilter=True, ref="cc", use_cached=True)
            for x, y in cont_locs:
                if x is not None and y is not None:
                    Input_Handler.click(x, y)
            
            update_coc(timeout=5, from_in_game=True)
            
            i += 1
        if time.time() - start > timeout:
            stop_coc(sleep=configs.SUSPEND_EMULATOR_ON_IDLE)
            raise Exception("Failed to start CoC")
        logger.info("CoC started")
        if not detailed: return True
        else: return True, "running"
    except (KeyboardInterrupt, SystemExit): raise
    except Exception:
        logger.exception("start_coc:")
        if not detailed: return False
        else: return False, "error"

def stop_coc(sleep=False, timeout=60):
    import time
    logger.info("Stopping CoC...")
    start = time.time()
    while time.time() - start < timeout:
        ADB_Manager.adbutils_device.shell("am force-stop com.supercell.clashofclans")
        if ADB_Manager.adbutils_device.shell("pidof com.supercell.clashofclans") == "": break
    to_system_home()
    if sleep: Emulator_Manager.sleep()
    logger.info("CoC stopped")

def update_coc(timeout=10, from_in_game=False):
    conn = ADB_Manager.uiautomator_device
    if not from_in_game:
        ADB_Manager.adbutils_device.shell('am start -a android.intent.action.VIEW -d "market://details?id=com.supercell.clashofclans"')
    else:
        try:
            conn(text="UPDATE").click(timeout=0)
        except (KeyboardInterrupt, SystemExit): raise
        except:
            logger.info("No update available")
            if not from_in_game: to_system_home()
            return
    
    try:
        conn(text="Update").click(timeout=timeout)
    except (KeyboardInterrupt, SystemExit): raise
    except:
        logger.info("No update available")
        pass
    if not from_in_game: to_system_home()

def in_builder_base():
    import numpy as np
    
    # First check for resource colors
    section = Frame_Handler.get_frame_section(0.95, 0.02, 1.0, 0.225, grayscale=False)
    resource_sections = [
        Frame_Handler.crop(section, 0.0, 0.33*i, 1.0, 0.33*(i+1)) for i in range(3)
    ]
    target_colors = [
        (255, 255, 87), # gold
        (158, 49, 255), # elixir
        (211, 236, 116), # gems
    ]
    found_all = True
    for sec, color in zip(resource_sections, target_colors):
        diff = abs(sec.astype(int) - np.array(color).reshape((1, 1, 3))).sum(2).flatten()
        if min(diff) > 10:
            found_all = False
            break
    if found_all: return True

    # Fallback to gold template matching
    return Frame_Handler.locate(
        Asset_Manager.upgrader_assets["builder_gold"],
        grayscale=False,
        prefilter=True,
        thresh=0.85
    ) != (None, None)

def to_builder_base(ref_cache=False):
    import cv2, time, numpy as np
    
    if ref_cache and TEMP_CACHE.get("location") == "builder_base": return
    
    TEMP_CACHE["location"] = "builder_base"
    
    if in_builder_base(): return
    
    for _ in range(3):
        Input_Handler.zoom(dir="in")
    for _ in range(2):
        Input_Handler.zoom(dir="out", percent=0.75)
    for _ in range(3):
        Input_Handler.swipe_right()
        Input_Handler.swipe_up()
    
    scale_templates = []
    for scale in np.arange(0.43, 0.47, 0.01):
        scale_templates.append(cv2.resize(Asset_Manager.misc_assets["boat_icon"], None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST))

    for _ in range(5):
        xys = Frame_Handler.batch_locate(scale_templates, grayscale=True, thresh=0.7, ref="cc")
        for x, y in xys:
            if x is None or y is None: continue
            Input_Handler.click(x, y)
            time.sleep(2)
            return
        Input_Handler.swipe(x1=0.5, y1=0.5, x2=0.25, y2=0.75, hold_end_time=100)

class classproperty:
    def __init__(self, func):
        self.func = func

    def __get__(self, obj, owner):
        return self.func(owner)

class Exit_Handler:
    RUN_AT_EXIT = []
    
    @classmethod
    def register(cls, func):
        import atexit
        if func in cls.RUN_AT_EXIT: return
        atexit.register(func)
        cls.RUN_AT_EXIT.append(func)
        return func

    @classmethod
    def handle_sig(cls, sig, frame):
        import signal, atexit
        for func in cls.RUN_AT_EXIT:
            try:
                func()
                atexit.unregister(func)
            except: pass
        if sig == signal.SIGINT:
            raise KeyboardInterrupt
        sys.exit(0)

    @classmethod
    def setup_signal_handlers(cls):
        import signal
        signals = [signal.SIGINT, signal.SIGTERM]
        if sys.platform != "win32":
            signals.append(signal.SIGHUP)
        for sig in signals:
            signal.signal(sig, cls.handle_sig)

Exit_Handler.setup_signal_handlers()

class Scheduler:
    from apscheduler.schedulers.background import BackgroundScheduler
    scheduler = BackgroundScheduler()
    scheduler.start()
    
    add_job = scheduler.add_job

class Disk_Cache(collections.UserDict):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.load_cache()
        Exit_Handler.register(self.save_cache)
    
    def __setitem__(self, key, value):
        from datetime import datetime, timedelta
        super().__setitem__(key, value)
        Scheduler.add_job(
            self.save_cache,
            trigger="date",
            run_date=datetime.now() + timedelta(seconds=10),
            id="save_cache",
            replace_existing=True
        )

    def load_cache(self):
        import json, portalocker
        if self.path.exists():
            with portalocker.Lock(self.path, "r", timeout=5) as f:
                self.update(json.load(f))
        return self.data

    def save_cache(self):
        import json, portalocker
        with portalocker.Lock(self.path, "w", timeout=5) as f:
            json.dump(self.data, f, indent=4)

Cache_Manager = Disk_Cache(CACHE_PATH)

class _Emulator_Manager:

    _pid = None
    _adb_port = None

    @classproperty
    def adb_port(cls):
        raise NotImplementedError

    @classproperty
    def adb_address(cls):
        return f"127.0.0.1:{cls.adb_port}"

    @classproperty
    def pid(cls):
        if cls._pid is None:
            cls._pid = Cache_Manager.get(f"{INSTANCE_ID}_emulator_pid", None)
        return cls._pid

    @classmethod
    def init(cls):
        Exit_Handler.register(cls.stop)
        cls.restart()

    @classmethod
    def check(cls):
        if cls.pid is not None:
            import psutil
            try:
                proc = psutil.Process(cls.pid)
                if proc.status() == psutil.STATUS_ZOMBIE:
                    return False
                return proc.is_running()
            except psutil.NoSuchProcess:
                return False
        elif cls.adb_address is not None:
            try:
                ADB_Manager.connect_once(cls.adb_address)
                return True
            except (KeyboardInterrupt, SystemExit): raise
            except: return False
        return False

    @classmethod
    def start(cls, instance_id=None, timeout=60):
        raise NotImplementedError

    @classmethod
    def stop(cls, timeout=60):
        raise NotImplementedError

    @classmethod
    def restart(cls):
        cls.stop()
        cls.start()

    @classmethod
    def sleep(cls):
        # psutil.Process.suspend()/resume() wrap the native suspend APIs on every platform
        import psutil

        if cls.pid is None:
            logger.warning(f"{cls.__name__} PID unset. Cannot sleep.")
            return

        try:
            psutil.Process(cls.pid).suspend()
        except psutil.NoSuchProcess:
            pass

    @classmethod
    def wake(cls):
        import psutil

        if cls.pid is None:
            logger.warning(f"{cls.__name__} PID unset. Cannot wake.")
            return

        try:
            psutil.Process(cls.pid).resume()
        except psutil.NoSuchProcess:
            pass

class BlueStacks_Manager(_Emulator_Manager):
    """
    BlueStacks internal instance name is NOT the same as the bot instance ID or the user-facing instance name.
    Generally should be of the form 'Pie64_X' 'Nougat64_X' 'Tiramisu64_X'
    """
    
    _internal_instance_name = None
    _conf_path = None
    
    @classproperty
    def internal_instance_name(cls, instance_id=None):
        import re
        
        if cls._internal_instance_name is not None:
            return cls._internal_instance_name
        
        instance_id = instance_id if instance_id is not None else INSTANCE_ID
        
        if cls._conf_path is None or not Path(cls._conf_path).exists():
            if sys.platform == "darwin":
                cls._conf_path = "/Users/Shared/Library/Application Support/BlueStacks/bluestacks.conf"
            elif sys.platform == "win32":
                cls._conf_path = r"C:\ProgramData\BlueStacks_nxt\bluestacks.conf"
            else:
                raise Exception("Unsupported OS")
            if not Path(cls._conf_path).exists():
                cls._conf_path = file_search("/", "bluestacks.conf", ["bluestacks"])

        if cls._conf_path is not None and Path(cls._conf_path).exists():
            pattern = re.compile(r'^bst\.instance\.([^.]+)\.display_name="?(.*?)"?$')
            for line in Path(cls._conf_path).read_text().splitlines():
                match = pattern.match(line)
                if match and match.group(2) == instance_id:
                    cls._internal_instance_name = match.group(1)
                    break

        if cls._internal_instance_name is None:
            raise RuntimeError(
                f"BlueStacks instance '{instance_id}' was not found. "
                "Rename the emulator instance to match INSTANCE_IDS."
            )

        return cls._internal_instance_name
    
    @classproperty
    def adb_port(cls):
        if cls._adb_port is not None:
            return cls._adb_port

        if cls._conf_path is None or not Path(cls._conf_path).exists():
            if sys.platform == "darwin":
                cls._conf_path = "/Users/Shared/Library/Application Support/BlueStacks/bluestacks.conf"
            elif sys.platform == "win32":
                cls._conf_path = r"C:\ProgramData\BlueStacks_nxt\bluestacks.conf"
            else:
                raise Exception("Unsupported OS")
            if cls._conf_path is None or not Path(cls._conf_path).exists():
                cls._conf_path = file_search("/", "bluestacks.conf", ["bluestacks"])

        if cls._adb_port is None and cls._conf_path is not None:
            if Path(cls._conf_path).exists():
                conf_data = Path(cls._conf_path).read_text()
                for line in conf_data.splitlines():
                    if line.startswith(f"bst.instance.{cls.internal_instance_name}.adb_port"):
                        cls._adb_port = line.split("=", 1)[1].strip().replace('"', '')
                        break

        if cls._adb_port is None:
            raise RuntimeError(
                f"ADB port for BlueStacks instance '{cls.internal_instance_name}' was not found."
            )

        return cls._adb_port

    @classmethod
    def start(cls, instance_id=None, timeout=60):
        import sys, subprocess, time
        
        instance_id = instance_id if instance_id is not None else INSTANCE_ID
        
        cls.wake()

        if cls.check():
            logger.info("Bluestacks already running.")
            return
        
        str_target_instance_name = cls.internal_instance_name if cls.internal_instance_name is not None else ""
        if sys.platform == "darwin":
            bin_path = BLUESTACKS_BIN_PATH if BLUESTACKS_BIN_PATH != "" else "/Applications/BlueStacks.app/Contents/MacOS/BlueStacks"
            if not Path(bin_path).exists():
                bin_path = file_search("/", "BlueStacks", ["bluestacks"])
            assert Path(bin_path).exists(), f"BlueStacks executable not found at {bin_path}"
            p = subprocess.Popen(
                [bin_path, "--instance", str_target_instance_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            cls._pid = p.pid
            Cache_Manager[f"{INSTANCE_ID}_emulator_pid"] = cls._pid
        elif sys.platform == "win32":
            bin_path = BLUESTACKS_BIN_PATH if BLUESTACKS_BIN_PATH != "" else r"C:\Program Files\BlueStacks_nxt\HD-Player.exe"
            if not Path(bin_path).exists():
                bin_path = file_search("/", "HD-Player.exe", ["bluestacks"])
            assert Path(bin_path).exists(), f"BlueStacks executable not found at {bin_path}"
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 7
            p = subprocess.Popen(
                [bin_path, "--instance", str_target_instance_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                startupinfo=startupinfo,
                creationflags=subprocess.DETACHED_PROCESS,
            )
            cls._pid = p.pid
            Cache_Manager[f"{INSTANCE_ID}_emulator_pid"] = cls._pid
        else:
            raise Exception("Unsupported OS")
        
        start_time = time.time()
        while time.time() - start_time < timeout:
            if cls.check():
                logger.info("BlueStacks started.")
                return
            time.sleep(0.5)
        
        raise Exception("BlueStacks failed to start.")

    @classmethod
    def stop(cls, timeout=60):
        import time, psutil

        cls.wake()

        if not cls.check():
            logger.info("BlueStacks stopped.")
            return

        try:
            ADB_Manager.adbutils_device.shell("reboot -p")
        except (KeyboardInterrupt, SystemExit): raise
        except: psutil.Process(cls.pid).terminate()

        start_time = time.time()
        while time.time() - start_time < timeout:
            if not cls.check():
                logger.info("BlueStacks stopped.")
                return
            time.sleep(0.5)
        
        raise Exception("BlueStacks failed to stop.")

class MuMu_Manager(_Emulator_Manager):
    """
    Instance identity is resolved via MuMuManager.exe's own "name" field for each vmindex,
    which must be renamed (in MuMu's multi-instance manager) to match the bot instance ID,
    same convention as BlueStacks_Manager.internal_instance_name.
    """

    _vmindex = None
    _adb_port = None
    _manager_path = None

    @classmethod
    def init(cls):
        if sys.platform == "darwin":
            raise Exception("MuMu Player is not supported on macOS yet. Use BlueStacks instead.")
        super().init()

    @classproperty
    def manager_path(cls):
        if cls._manager_path is not None and Path(cls._manager_path).exists():
            return cls._manager_path

        bin_path = getattr(configs, "MUMU_BIN_PATH", "") or r"C:\Program Files\Netease\MuMuPlayer\nx_main\MuMuManager.exe"
        if not Path(bin_path).exists():
            bin_path = file_search("/", "MuMuManager.exe", ["netease", "mumu"])
        assert bin_path is not None and Path(bin_path).exists(), f"MuMuManager.exe not found at {bin_path}"
        cls._manager_path = bin_path
        return cls._manager_path

    @classmethod
    def _run(cls, *args):
        import subprocess, json
        res = subprocess.run([cls.manager_path, *args], capture_output=True, text=True)
        return json.loads(res.stdout) if res.stdout.strip() else {}

    @classproperty
    def vmindex(cls, instance_id=None):
        if cls._vmindex is not None:
            return cls._vmindex

        instance_id = instance_id if instance_id is not None else INSTANCE_ID
        info = cls._run("info", "--vmindex", "all")
        for index, data in info.items():
            if data.get("name") == instance_id:
                cls._vmindex = index
                break
        else:
            raise Exception(f"No MuMu instance named '{instance_id}' found. Rename it in MuMu's multi-instance manager to match INSTANCE_IDS.")

        return cls._vmindex

    @classproperty
    def adb_port(cls):
        if cls._adb_port is not None:
            return cls._adb_port

        info = cls._run("info", "--vmindex", cls.vmindex)
        port = info.get("adb_port")
        if port is not None:
            cls._adb_port = str(port)
        else:
            # ponytail: MuMu only reports adb_port once the instance is running; before that,
            # fall back to its default multi-instance port formula (base 16384, step 32/index).
            # Upgrade path: verify this formula still holds if MuMu changes its port scheme.
            cls._adb_port = str(16384 + 32 * int(cls.vmindex))
        return cls._adb_port

    @classproperty
    def pid(cls):
        if cls._pid is not None:
            return cls._pid

        info = cls._run("info", "--vmindex", cls.vmindex)
        pid = info.get("pid")
        if pid is not None:
            cls._pid = int(pid)
        return cls._pid

    @classmethod
    def start(cls, timeout=60):
        import time
        
        cls.wake()

        if cls.check():
            logger.info("MuMu already running.")
            return

        cls._run("control", "--vmindex", cls.vmindex, "launch")

        start_time = time.time()
        while time.time() - start_time < timeout:
            if cls.check():
                logger.info("MuMu started.")
                return
            time.sleep(0.5)

        raise Exception("MuMu failed to start.")

    @classmethod
    def stop(cls, timeout=60):
        import time

        cls.wake()

        if not cls.check():
            logger.info("MuMu stopped.")
            return
        cls._run("control", "--vmindex", cls.vmindex, "shutdown")

        start_time = time.time()
        while time.time() - start_time < timeout:
            if not cls.check():
                logger.info("MuMu stopped.")
                return
            time.sleep(0.5)

        raise Exception("MuMu failed to stop.")

Emulator_Manager = {"bluestacks": BlueStacks_Manager, "mumu": MuMu_Manager}[getattr(configs, "EMULATOR_TYPE", "bluestacks")]

class Task_Handler:
    
    cache_valid = False
    cached_exclusions = []
    task_defaults = {
        "home_base_priority": "PRIORITY_HOME_BASE_UPGRADES",
        "home_lab_priority": "PRIORITY_HOME_LAB_UPGRADES",
        "pet_house_priority": "PRIORITY_PETS_UPGRADES",
        "builder_base_priority": "PRIORITY_BUILDER_BASE_UPGRADES",
        "builder_lab_priority": "PRIORITY_BUILDER_LAB_UPGRADES",
        "heroes": "UPGRADE_HEROES",
        "home_base": "UPGRADE_HOME_BASE",
        "builder_base": "UPGRADE_BUILDER_BASE",
        "home_lab": "UPGRADE_HOME_LAB",
        "builder_lab": "UPGRADE_BUILDER_LAB",
        "pet_house": "UPGRADE_PETS",
        "seasonal_defense": "UPGRADE_SEASONAL_DEFENSE",
        "home_attacks": "ATTACK_HOME_BASE",
        "builder_attacks": "ATTACK_BUILDER_BASE",
        "lab_assistant": "ASSIGN_LAB_ASSISTANT",
        "builder_apprentice": "ASSIGN_BUILDER_APPRENTICE",
    }
    
    @classmethod
    def get_exclusions(cls, use_cached=False):
        import requests
        
        if use_cached and cls.cache_valid:
            return cls.cached_exclusions
        if WEB_APP_URL != "":
            res = requests.get(
                f"{WEB_APP_URL}/instances/{INSTANCE_ID}/exclude",
                timeout=(10, 20)
            )
            if res.status_code == 200:
                cls.cache_valid = True
                cls.cached_exclusions = res.json().get("exclusions", [])
                return cls.cached_exclusions
        elif configs.LOCAL_GUI and TEMP_CACHE.get("gui_port") is not None:
            res = requests.get(
                f"http://localhost:{TEMP_CACHE['gui_port']}/instances/{INSTANCE_ID}/exclude",
                timeout=(10, 20)
            )
            if res.status_code == 200:
                cls.cache_valid = True
                cls.cached_exclusions = res.json().get("exclusions", [])
                return cls.cached_exclusions
        return None

    @classmethod
    def excluded(cls, task_name, use_cached=False):
        try:
            assert task_name in cls.task_defaults, "Invalid task name"
            exclusions = cls.get_exclusions(use_cached=use_cached)
            if exclusions is not None:
                return task_name in exclusions
            raise Exception("No external exclusion source available")
        except (KeyboardInterrupt, SystemExit): raise
        except Exception as e:
            logger.error(f"Task_Handler.excluded: {e}")
            return not getattr(configs, cls.task_defaults[task_name], False)

class OCR_Handler:
    
    backoff_time = 0
    
    @classmethod
    def get_text(cls, frame):
        import time
        if configs.GROQ_API_KEY != "":
            if time.time() > cls.backoff_time:
                try: return cls.external_ocr(frame)
                except (KeyboardInterrupt, SystemExit): raise
                except: cls.backoff_time = time.time() + 600
        return cls.local_ocr(frame)

    @classmethod
    def local_ocr(cls, frame):
        if sys.platform == "darwin":
            try:
                import ocrmac, PIL
                return ocrmac.OCR(
                    PIL.Image.fromarray(frame),
                    recognition_level="accurate",
                    language_preference=["en-US"],
                    detail=False
                )
            except (KeyboardInterrupt, SystemExit): raise
            except:
                logger.warning("ocrmac not available, falling back to easyocr")

        if not hasattr(cls, 'reader'):
            import easyocr
            cls.reader = easyocr.Reader(['en'], gpu=True)
        result = cls.reader.readtext(frame, detail=0)
        return [text for text in result if text.strip()]

    @classmethod
    def external_ocr(cls, frame):
        import cv2, base64
        from groq import Groq
        
        base64_img = base64.b64encode(cv2.imencode(".jpg", frame)[1]).decode("utf-8")
        client = Groq(api_key=configs.GROQ_API_KEY, timeout=10, max_retries=0)
        chat_completion = client.chat.completions.create(
            model="meta-llama/llama-4-scout-17b-16e-instruct",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "what text is in this image? respond ONLY with the text. if there is no text respond with ~"},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpg;base64,{base64_img}",
                            },
                        },
                    ],
                }
            ],
        )
        return chat_completion.choices[0].message.content.replace('~', '').splitlines()

class Asset_Manager:
    fonts = {}
    misc_assets = {}
    upgrader_assets = {}
    attacker_assets = {}
    
    @staticmethod
    def resource_path(rel_path):
        import sys
        from pathlib import Path
        if hasattr(sys, "_MEIPASS"):
            base_path = Path(sys._MEIPASS)
        else:
            base_path = Path(__file__).parent.parent.resolve()
        return base_path / rel_path
    
    @classmethod
    def load_fonts(cls):
        import os
        cls.fonts = {}
        path = cls.resource_path("assets/fonts")
        for file in os.listdir(path):
            cls.fonts[file.replace('.ttf', '')] = str(path / file)

    @classmethod
    def load_misc_assets(cls):
        import os, cv2
        assets = {}
        path = cls.resource_path("assets/misc")
        for file in os.listdir(path):
            if not file.endswith('.png'): continue
            assets[file.replace('.png', '')] = cv2.cvtColor(cv2.imread(path / file, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        cls.misc_assets = assets
    
    @classmethod
    def load_upgrader_assets(cls):
        import os, cv2
        assets = {}
        path = cls.resource_path("assets/upgrader")
        for file in os.listdir(path):
            if not file.endswith('.png'): continue
            assets[file.replace('.png', '')] = cv2.cvtColor(cv2.imread(path / file, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        cls.upgrader_assets = assets

    @classmethod
    def load_attacker_assets(cls):
        import os, cv2
        assets = {}
        path = cls.resource_path("assets/attacker")
        for file in os.listdir(path):
            if not file.endswith('.png'): continue
            assets[file.replace('.png', '')] = cv2.cvtColor(cv2.imread(path / file, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        cls.attacker_assets = assets

Asset_Manager.load_misc_assets()
Asset_Manager.load_upgrader_assets()
Asset_Manager.load_attacker_assets()
Asset_Manager.load_fonts()

class DeviceProxy:
    def __init__(self, manager_cls, private_attr_name, max_retries=1):
        self._manager_cls = manager_cls
        self._private_attr_name = private_attr_name
        self._max_retries = max_retries

    @property
    def _real_device(self):
        return getattr(self._manager_cls, self._private_attr_name)

    def _ensure_device(self):
        device = self._real_device
        if device is None:
            if not self._manager_cls.connect():
                raise RuntimeError("Device is not connected and auto-reconnect failed.")
            device = self._real_device
        return device

    def _execute(self, func_getter, context_name, *args, **kwargs):
        attempts = 0
        while True:
            device = self._ensure_device()
            target = func_getter(device)
            
            try:
                return target(*args, **kwargs)
            except (KeyboardInterrupt, SystemExit): 
                raise
            except (AttributeError, NotImplementedError): 
                raise
            except Exception as e:
                if attempts >= self._max_retries:
                    if self._max_retries == 0:
                        raise
                    raise RuntimeError(f"Action '{context_name}' failed, and max retries ({self._max_retries}) exceeded.") from e
                
                attempts += 1
                logger.exception(f"DeviceProxy.{context_name} failed (attempt {attempts}/{self._max_retries}), reconnecting...")
                
                if not self._manager_cls.connect():
                    raise RuntimeError(f"Action '{context_name}' failed, and auto-reconnection timed out.") from e

    def __call__(self, *args, **kwargs):
        return self._execute(lambda d: d, "__call__", *args, **kwargs)

    def __getattr__(self, name):
        device = self._ensure_device()
        attr = getattr(device, name)

        if callable(attr):
            def wrapper(*args, **kwargs):
                return self._execute(lambda d: getattr(d, name), name, *args, **kwargs)
            return wrapper
        
        return attr

class ADB_Manager:
    import uiautomator2 as u2
    from adbutils import AdbDevice
    from pyminitouch import MNTDevice
    
    _adbutils_device : AdbDevice | None = None
    _minitouch_device : MNTDevice | None = None
    _uiautomator_device : u2.Device | None = None

    @classmethod
    def is_connected(cls):
        import adbutils

        if cls._adbutils_device is None or cls._minitouch_device is None or cls._uiautomator_device is None:
            return False

        try:
            device_list = adbutils.adb.device_list()
            if cls._adbutils_device.serial not in [d.serial for d in device_list]: return False
            return True
        except (KeyboardInterrupt, SystemExit): raise
        except:
            return False

    @classmethod
    def connect_once(cls, addr=None):
        import subprocess, adbutils, os, shutil
        import uiautomator2 as u2
        from pyminitouch import MNTDevice
        
        if addr is None: addr = ADB_ADDRESS
        if ADB_ABS_DIR != "": os.environ["PATH"] = ADB_ABS_DIR + os.pathsep + os.environ["PATH"]
        adb_executable = shutil.which("adb")
        if sys.platform == "win32" and getattr(configs, "EMULATOR_TYPE", "bluestacks") == "bluestacks":
            bluestacks_adb = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BlueStacks_nxt" / "HD-Adb.exe"
            if bluestacks_adb.exists(): adb_executable = str(bluestacks_adb)
        if adb_executable is None:
            raise FileNotFoundError("ADB executable not found. Set ADB_ABS_DIR to its directory.")
        os.environ["ADBUTILS_ADB_PATH"] = adb_executable
        import pyminitouch.config
        pyminitouch.config.ADB_EXECUTOR = adb_executable
        import pyminitouch.connection
        pyminitouch.connection._ADB = adb_executable
        # if cls.is_connected(): return
        subprocess.run([adb_executable, "start-server"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        res = adbutils.adb.connect(addr)
        if "connected" not in res:
            subprocess.run([adb_executable, "kill-server"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            raise Exception("Failed to connect to ADB.")
        devices = []
        try:
            d1 = adbutils.device(addr)
            d2 = MNTDevice(addr)
            d3 = u2.connect(addr)
            devices = [d1, d2, d3]
            Exit_Handler.register(d2.stop)
        except (KeyboardInterrupt, SystemExit): raise
        except:
            subprocess.run([adb_executable, "kill-server"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            raise Exception("Failed to get ADB device.")
        cls._adbutils_device, cls._minitouch_device, cls._uiautomator_device = devices
    
    @classmethod
    def connect(cls, timeout=60):
        import time
        start = time.time()
        while time.time() - start < timeout:
            try:
                cls.connect_once()
                logger.info("Connected to ADB.")
                return True
            except (KeyboardInterrupt, SystemExit): raise
            except Exception:
                logger.error("Failed to connect to ADB. Retrying...")
            time.sleep(0.5)
        logger.error("Failed to connect to ADB.")
        return False

    @classproperty
    def adbutils_device(cls):
        if cls._adbutils_device is None: cls.connect()
        return DeviceProxy(cls, "_adbutils_device")

    @classproperty
    def minitouch_device(cls):
        if cls._minitouch_device is None: cls.connect()
        return DeviceProxy(cls, "_minitouch_device")

    @classproperty
    def uiautomator_device(cls):
        if cls._uiautomator_device is None: cls.connect()
        return DeviceProxy(cls, "_uiautomator_device", max_retries=0)

    @classproperty
    def adbutils_device_no_retry(cls):
        if cls._adbutils_device is None: cls.connect()
        return DeviceProxy(cls, "_adbutils_device", max_retries=0)

    @classproperty
    def minitouch_device_no_retry(cls):
        if cls._minitouch_device is None: cls.connect()
        return DeviceProxy(cls, "_minitouch_device", max_retries=0)

    @classproperty
    def uiautomator_device_no_retry(cls):
        if cls._uiautomator_device is None: cls.connect()
        return DeviceProxy(cls, "_uiautomator_device", max_retries=0)

class Input_Handler:
    @classmethod
    def _to_raw(cls, x_frac, y_frac):
        raw_w = int(ADB_Manager.minitouch_device.connection.max_x)
        raw_h = int(ADB_Manager.minitouch_device.connection.max_y)
        if raw_w >= raw_h:
            return int(x_frac * raw_w), int(y_frac * raw_h)
        # ponytail: not a "can't be set to landscape" limitation -- the display is
        # landscape (WINDOW_DIMS) same as any other emulator. MuMu's virtual touch
        # device just reports raw axes in native-portrait order regardless of the
        # display orientation, so we compensate for that rotation here. Assumes a
        # 90deg CW rotation, the common case for phone-profile emulators; upgrade
        # path: detect rotation direction if a 270deg case is ever seen.
        return int(raw_w - y_frac * raw_w), int(x_frac * raw_h)

    @classmethod
    def down(cls, x, y, pointer=0):
        from pyminitouch import CommandBuilder
        if x < 0: x = 1 + x
        if y < 0: y = 1 + y
        x, y = cls._to_raw(x, y)
        builder = CommandBuilder()
        if isinstance(pointer, int):
            builder.down(pointer, x, y, 100)
        elif isinstance(pointer, (list, tuple)):
            for p in enumerate(pointer):
                builder.down(p, x, y, 100)
        builder.publish(ADB_Manager.minitouch_device.connection)

    @classmethod
    def up(cls, pointer=0):
        from pyminitouch import CommandBuilder
        builder = CommandBuilder()
        if isinstance(pointer, int):
            builder.up(pointer)
        elif isinstance(pointer, (list, tuple)):
            for p in enumerate(pointer):
                builder.up(p)
        builder.publish(ADB_Manager.minitouch_device.connection)

    @classmethod
    def click(cls, x, y, n=1, delay=0, pointer=0):
        import time
        from pyminitouch import CommandBuilder
        if x < 0: x = 1 + x
        if y < 0: y = 1 + y
        x, y = cls._to_raw(x, y)
        builder = CommandBuilder()
        for _ in range(n):
            builder.down(pointer, x, y, 100)
            builder.commit()
            builder.up(pointer)
            builder.publish(ADB_Manager.minitouch_device.connection)
            time.sleep(delay)

    @classmethod
    def click_exit(cls, x=0.99, y=0.99, n=1, delay=0):
        cls.click(x, y, n, delay=delay)

    @classmethod
    def multi_click(cls, x1, y1, x2, y2, duration=0):
        ADB_Manager.minitouch_device.tap([cls._to_raw(x1, y1), cls._to_raw(x2, y2)], duration=duration)

    @classmethod
    def swipe(cls, x1, y1, x2, y2, duration=100, hold_end_time=0, inter_points=0, pointer=0):
        import time, numpy as np
        from pyminitouch import CommandBuilder

        if x1 < 0: x1 = 1 + x1
        if y1 < 0: y1 = 1 + y1
        if x2 < 0: x2 = 1 + x2
        if y2 < 0: y2 = 1 + y2

        builder = CommandBuilder()

        x1, y1 = cls._to_raw(x1, y1)
        x2, y2 = cls._to_raw(x2, y2)

        x_points = np.linspace(x1, x2, inter_points + 2, dtype=int)
        y_points = np.linspace(y1, y2, inter_points + 2, dtype=int)
        dt = duration / (inter_points + 1)
        
        builder.down(pointer, x1, y1, pressure=100)
        builder.publish(ADB_Manager.minitouch_device.connection)
        for x, y in zip(x_points, y_points):
            builder.move(pointer, x, y, pressure=100)
            builder.publish(ADB_Manager.minitouch_device.connection)
            if dt > 0: time.sleep(dt / 1000)
        if hold_end_time > 0: time.sleep(hold_end_time / 1000)
        builder.up(pointer)
        builder.publish(ADB_Manager.minitouch_device.connection)

    @classmethod
    def swipe_up(cls, y1=1.0, y2=0.0, x=1.0, **kwargs):
        cls.swipe(x, y1, x, y2, **kwargs)

    @classmethod
    def swipe_down(cls, y1=0.1, y2=1.0, x=1.0, **kwargs):
        cls.swipe(x, y1, x, y2, **kwargs)

    @classmethod
    def swipe_left(cls, x1=1.0, x2=0.0, y=1.0, **kwargs):
        cls.swipe(x1, y, x2, y, **kwargs)

    @classmethod
    def swipe_right(cls, x1=0.0, x2=1.0, y=1.0, **kwargs):
        cls.swipe(x1, y, x2, y, **kwargs)

    @classmethod
    def zoom(cls, dir="out", percent=1.0):
        from pyminitouch import CommandBuilder
        
        builder = CommandBuilder()

        left_in = cls._to_raw(0.15 + 0.30*percent, 0.5)
        left_out = cls._to_raw(0.15, 0.5)
        right_in = cls._to_raw(0.85 - 0.30*percent, 0.5)
        right_out = cls._to_raw(0.85, 0.5)
        
        start = [left_in, right_in] if dir=="in" else [left_out, right_out]
        end = [left_out, right_out] if dir=="in" else [left_in, right_in]
        
        builder.down(0, *start[0], pressure=100)
        builder.down(1, *start[1], pressure=100)
        builder.publish(ADB_Manager.minitouch_device.connection)
        builder.move(0, *end[0], pressure=100)
        builder.move(1, *end[1], pressure=100)
        builder.commit()
        builder.publish(ADB_Manager.minitouch_device.connection)
        builder.up(0)
        builder.up(1)
        builder.publish(ADB_Manager.minitouch_device.connection)

class Frame_Handler:
    pool = None
    cached_frame = None

    @classmethod
    def grayscale(cls, frame):
        import cv2
        if len(frame.shape) == 3:
            frame = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
        return frame
    
    @classmethod
    def high_contrast(cls, frame, thresh=200):
        frame = cls.grayscale(frame)
        frame[frame < thresh] = 0
        return frame
    
    @classmethod
    def crop(cls, frame, x1, y1, x2, y2):
        if x1 < 0: x1 = 1 + x1
        if y1 < 0: y1 = 1 + y1
        if x2 < 0: x2 = 1 + x2
        if y2 < 0: y2 = 1 + y2
        h, w = frame.shape[:2]
        return frame[int(h*y1):int(h*y2), int(w*x1):int(w*x2)]
    
    @classmethod
    def prefilter(cls, source, target):
        import numpy as np
        
        def pack(img):
            if img.ndim == 2: return img.astype(np.uint32)
            else: return (
                (img[..., 0].astype(np.uint32) << 16) |
                (img[..., 1].astype(np.uint32) << 8)  |
                (img[..., 2].astype(np.uint32))
            )

        mask_not_in_img1 = ~np.isin(pack(target), np.unique(pack(source)))
        out = target.copy()
        out[mask_not_in_img1] = 0
        return out

    @classmethod
    def get_frame(cls, grayscale=True, high_contrast=False, thresh=200, use_cached=False):
        import cv2, numpy as np
        if use_cached and cls.cached_frame is not None:
            frame = cls.cached_frame.copy()
        else:
            try: frame = ADB_Manager.adbutils_device_no_retry.framebuffer() # faster than screenshot but potentially unstable
            except (KeyboardInterrupt, SystemExit): raise
            except: frame = ADB_Manager.adbutils_device.screenshot()
            frame = np.array(frame)[..., :3]
            frame = cv2.resize(frame, WINDOW_DIMS, interpolation=cv2.INTER_NEAREST)
            cls.cached_frame = frame.copy()
        # if configs.DEBUG: cls.save_frame(frame, "frame.png")
        if high_contrast: frame = cls.high_contrast(frame, thresh)
        elif grayscale: frame = cls.grayscale(frame)
        return frame

    @classmethod
    def get_frame_section(cls, x1, y1, x2, y2, high_contrast=False, thresh=200, grayscale=True, use_cached=False):
        frame = cls.get_frame(grayscale=grayscale, high_contrast=high_contrast, thresh=thresh, use_cached=use_cached)
        frame = cls.crop(frame, x1, y1, x2, y2)
        return frame

    @classmethod
    def save_frame(cls, frame, filename="frame.png"):
        import cv2
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        filename = f"{INSTANCE_ID}_{filename}" if INSTANCE_ID not in (None, "") else filename
        cv2.imwrite(DEBUG_DIR / filename, cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))

    @classmethod
    def screenshot(cls, filename="screenshot.png", grayscale=False):
        frame = cls.get_frame(grayscale=grayscale)
        cls.save_frame(frame, filename)
    
    @classmethod
    def locate(
        cls,
        template,
        frame=None,
        grayscale=True,
        thresh=0,
        ref="cc",
        null_val=None,
        normalize=True,
        prefilter=False,
        return_confidence=False,
        return_all=False,
        use_cached=False,
    ):
        import cv2, numpy as np

        if grayscale: template = cls.grayscale(template)
        h, w = template.shape[:2]
        if frame is None:
            frame = cls.get_frame(grayscale=grayscale, use_cached=use_cached)
        elif grayscale: frame = cls.grayscale(frame)
        if prefilter: frame = cls.prefilter(template, frame)
        fh, fw = frame.shape[:2]
        nh = fh if normalize else 1
        nw = fw if normalize else 1
        
        if h > fh or w > fw:
            if return_all:
                return []
            if return_confidence:
                return null_val, null_val, 0
            return null_val, null_val

        res = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        # logger.debug(f"locate confidence: {max_val}")

        if return_all:
            ys, xs = np.where(res >= thresh)
            results = []
            for (x_loc, y_loc, val) in zip(xs, ys, res[ys, xs]):
                if ref[0] == 'c':
                    x_loc += w / 2
                elif ref[0] == 'r':
                    x_loc += w
                if ref[1] == 'c':
                    y_loc += h / 2
                elif ref[1] == 'b':
                    y_loc += h

                if return_confidence:
                    results.append((x_loc / nw, y_loc / nh, float(val)))
                else:
                    results.append((x_loc / nw, y_loc / nh))
            if len(results) == 0: results = [(null_val, null_val, 0)] if return_confidence else [(null_val, null_val)]

            results.sort(key=lambda r: r[-1] if return_confidence else 0, reverse=True)
            return results
        
        if max_val > thresh:
            x_loc, y_loc = max_loc
            if ref[0] == 'c': x_loc += w / 2
            elif ref[0] == 'r': x_loc += w
            if ref[1] == 'c': y_loc += h / 2
            elif ref[1] == 'b': y_loc += h
            if return_confidence:
                return x_loc / nw, y_loc / nh, max_val
            else:
                return x_loc / nw, y_loc / nh
        if return_confidence:
            return null_val, null_val, max_val
        return null_val, null_val

    @classmethod
    def batch_locate(cls, templates, frame=None, grayscale=True, thresh=0, ref="cc", null_val=None, normalize=True, prefilter=False, return_confidence=False, return_all=False, use_cached=False):
        from concurrent.futures import ThreadPoolExecutor
        
        if cls.pool is None:
            cls.pool = ThreadPoolExecutor()
            Exit_Handler.register(cls.pool.shutdown)
        
        frame = cls.get_frame(grayscale=grayscale, use_cached=use_cached) if frame is None else frame
        
        threads = []
        for template in templates:
            threads.append(cls.pool.submit(
                cls.locate,
                template=template,
                frame=frame,
                grayscale=grayscale,
                thresh=thresh,
                ref=ref,
                null_val=null_val,
                normalize=normalize,
                prefilter=prefilter,
                return_confidence=return_confidence,
                return_all=return_all
            ))
        return [thread.result() for thread in threads]

class Dev_Tools:
    @classmethod
    def optimal_template_font_size(cls, frame, text, font, font_size_range=(1, 100), color=(255, 255, 255), grayscale=True, prefilter=True, return_results=False, plot_results=False):
        import numpy as np, matplotlib.pyplot as plt
        templates = [render_text(text, font, size, color) for size in range(font_size_range[0], font_size_range[1] + 1)]
        results = Frame_Handler.batch_locate(templates, frame=frame, grayscale=grayscale, prefilter=prefilter, return_confidence=True)
        confidences = [res[2] for res in results]
        highest_conf = max(confidences)
        optimal_size = confidences.index(highest_conf) + font_size_range[0]
        
        if plot_results:
            plt.plot(np.arange(font_size_range[0], font_size_range[1] + 1), confidences)
            plt.xlabel("Font Size")
            plt.ylabel("Confidence")
            plt.title(f"Optimal Font Size: {optimal_size} ({highest_conf:.2f})")
            plt.show()
        
        if return_results:
            return optimal_size, results
        return optimal_size

    @classmethod
    def optimal_template_scale(cls, frame, template, scale_range=(0.1, 1.0), step=0.1, grayscale=True, prefilter=True, return_results=False, plot_results=False):
        import cv2, numpy as np, matplotlib.pyplot as plt
        scale_range = np.arange(scale_range[0], scale_range[1] + step, step)
        templates = [cv2.resize(template, (0, 0), fx=scale, fy=scale) for scale in scale_range]
        results = Frame_Handler.batch_locate(templates, frame=frame, grayscale=grayscale, prefilter=prefilter, return_confidence=True)
        confidences = [res[2] for res in results]
        highest_conf = max(confidences)
        optimal_size = scale_range[confidences.index(highest_conf)]
        
        if plot_results:
            plt.plot(scale_range, confidences)
            plt.xlabel("Scale")
            plt.ylabel("Confidence")
            plt.title(f"Optimal Scale: {optimal_size:.2f} ({highest_conf:.2f})")
            plt.show()
        
        if return_results:
            return optimal_size, results
        return optimal_size
