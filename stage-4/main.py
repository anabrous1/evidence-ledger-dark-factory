import copy
import json
import os
import re
import sys
import threading
import itertools
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from functools import cmp_to_key


PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
VERSION_RE = re.compile(r"^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$")
DATA_FILE = os.environ.get("EXPOSURE_DATA_FILE", "/data/exposure.json")


def duplicate_check(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def strict_json(raw):
    if not raw:
        raise ValueError("missing body")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=duplicate_check)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise ValueError("invalid json")


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def exact_keys(obj, keys):
    return isinstance(obj, dict) and set(obj.keys()) == set(keys)


def has_keys(obj, allowed, required):
    return isinstance(obj, dict) and set(obj.keys()).issubset(set(allowed)) and set(required).issubset(set(obj.keys()))


def version_parse(text):
    if not isinstance(text, str) or not VERSION_RE.fullmatch(text):
        return None
    return tuple(int(part) for part in text.split("."))


def version_newer(a, b):
    return version_parse(a) > version_parse(b)


def range_contains(rng, text, ecosystem="plain"):
    introduced = rng["introduced"]
    fixed = rng["fixed"]
    if introduced is not None and version_compare(ecosystem, text, introduced) < 0:
        return False
    if fixed is not None and version_compare(ecosystem, text, fixed) >= 0:
        return False
    return True


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


ECOSYSTEMS = ("plain", "wren", "heron", "crane")


def valid_number(text):
    return isinstance(text, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,8})", text) is not None


def plain_key(text):
    if not isinstance(text, str) or len(text) > 64:
        return None
    if not re.fullmatch(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})", text):
        return None
    return tuple(int(x) for x in text.split("."))


def wren_key(text):
    if not isinstance(text, str) or len(text) > 64:
        return None
    match = re.fullmatch(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", text)
    if not match:
        return None
    core = tuple(int(x) for x in text.split("+", 1)[0].split("-", 1)[0].split("."))
    pre = match.group(1)
    prerelease = pre.split(".") if pre is not None else None
    return (core, prerelease)


def heron_key(text):
    if not isinstance(text, str) or len(text) > 64:
        return None
    match = re.fullmatch(r"(?:(0|[1-9][0-9]{0,8})!)?((?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){0,4})(?:(\.dev|\.post|a|b|rc)(0|[1-9][0-9]{0,8}))?", text)
    if not match:
        return None
    epoch = int(match.group(1)) if match.group(1) else 0
    release_text = match.group(2)
    release = tuple(int(x) for x in release_text.split("."))
    kind = match.group(3)
    number = int(match.group(4)) if match.group(4) else 0
    if kind is None:
        suffix_rank = 4
    elif kind == ".dev":
        suffix_rank = 0
    elif kind == "a":
        suffix_rank = 1
    elif kind == "b":
        suffix_rank = 2
    elif kind == "rc":
        suffix_rank = 3
    else:
        suffix_rank = 5
    return epoch, release, suffix_rank, number


def crane_runs(text):
    runs = []
    i = 0
    while i < len(text):
        digit_run = text[i].isdigit()
        j = i
        while j < len(text) and text[j].isdigit() == digit_run:
            j += 1
        runs.append((digit_run, text[i:j]))
        i = j
    return runs


def crane_part_compare(a, b):
    ar = crane_runs(a)
    br = crane_runs(b)
    length = max(len(ar), len(br))
    def nondigit_rank(char):
        if char == "~":
            return -1
        if char == "":
            return 0
        if char == ".":
            return 300
        if char == "+":
            return 400
        if char.isalpha():
            return 100 + ord(char)
        return 50
    for i in range(length):
        ad = ar[i][0] if i < len(ar) else False
        av = ar[i][1] if i < len(ar) else ""
        bd = br[i][0] if i < len(br) else False
        bv = br[i][1] if i < len(br) else ""
        if ad and bd:
            ai = int(av) if av else 0
            bi = int(bv) if bv else 0
            if ai != bi:
                return -1 if ai < bi else 1
        elif not ad and not bd:
            run_len = max(len(av), len(bv))
            for j in range(run_len):
                ca = av[j] if j < len(av) else ""
                cb = bv[j] if j < len(bv) else ""
                ra = nondigit_rank(ca)
                rb = nondigit_rank(cb)
                if ra != rb:
                    return -1 if ra < rb else 1
        else:
            # A digit run is compared as an integer; an empty run is 0.
            ai = int(av) if ad and av else 0
            bi = int(bv) if bd and bv else 0
            if ai != bi:
                return -1 if ai < bi else 1
    return 0


def crane_key(text):
    if not isinstance(text, str) or len(text) > 64:
        return None
    match = re.fullmatch(r"(?:(0|[1-9][0-9]{0,8}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?", text)
    if not match:
        return None
    upstream = match.group(2)
    revision = match.group(3) if match.group(3) is not None else "0"
    if any(len(run) > 9 for run in re.findall(r"[0-9]+", upstream + revision)):
        return None
    return int(match.group(1) or 0), upstream, revision


def version_key(ecosystem, text):
    if not isinstance(text, str) or len(text) > 64:
        return None
    if ecosystem == "plain":
        return plain_key(text)
    if ecosystem == "wren":
        return wren_key(text)
    if ecosystem == "heron":
        return heron_key(text)
    if ecosystem == "crane":
        return crane_key(text)
    return None


def compare_plain_version(a, b):
    return (a > b) - (a < b)


def compare_wren(a, b):
    ac, ap = a
    bc, bp = b
    if ac != bc:
        return (ac > bc) - (ac < bc)
    if ap is None and bp is not None:
        return 1
    if ap is not None and bp is None:
        return -1
    if ap is not None:
        for ai, bi in zip(ap, bp):
            an = ai.isdigit()
            bn = bi.isdigit()
            if an and bn:
                av, bv = int(ai), int(bi)
            elif an != bn:
                return 1 if an else -1
            else:
                av, bv = ai, bi
            if av != bv:
                return (av > bv) - (av < bv)
        if len(ap) != len(bp):
            return (len(ap) > len(bp)) - (len(ap) < len(bp))
    return 0


def compare_heron(a, b):
    ae, ar, ak, an = a
    be, br, bk, bn = b
    if ae != be:
        return (ae > be) - (ae < be)
    length = max(len(ar), len(br))
    arp = ar + (0,) * (length - len(ar))
    brp = br + (0,) * (length - len(br))
    if arp != brp:
        return (arp > brp) - (arp < brp)
    if ak != bk:
        return (ak > bk) - (ak < bk)
    if an != bn:
        return (an > bn) - (an < bn)
    return 0


def compare_crane(a, b):
    ae, au, ar = a
    be, bu, br = b
    if ae != be:
        return (ae > be) - (ae < be)
    c = crane_part_compare(au, bu)
    if c:
        return c
    return crane_part_compare(ar, br)


def version_compare(ecosystem, a, b):
    ak = version_key(ecosystem, a)
    bk = version_key(ecosystem, b)
    if ecosystem == "plain":
        return compare_plain_version(ak, bk)
    if ecosystem == "wren":
        return compare_wren(ak, bk)
    if ecosystem == "heron":
        return compare_heron(ak, bk)
    return compare_crane(ak, bk)


def version_same(ecosystem, a, b):
    return version_compare(ecosystem, a, b) == 0


def package_key(ecosystem, package):
    return ecosystem + "\0" + package


def split_package_key(key):
    return tuple(key.split("\0", 1))


def batch_requirements_hold(running, releases, ecosystem, changes):
    simulated = copy.deepcopy(running)
    for key, version in changes.items():
        simulated[key] = version
    for key, version in simulated.items():
        if key == "_last_scan_day":
            continue
        eco, package = split_package_key(key)
        if eco != ecosystem:
            continue
        record = None
        for candidate in releases.get(key, []):
            text = candidate["text"] if isinstance(candidate, dict) else candidate
            if version_same(ecosystem, text, version):
                record = candidate
                break
        if not isinstance(record, dict):
            continue
        for requirement in record.get("requires", []):
            required_key = package_key(ecosystem, requirement["package"])
            required_version = simulated.get(required_key)
            if required_version is None or not range_contains(requirement["range"], required_version, ecosystem):
                return False
    return True


def minimum_closing_set(state, dep_id, day, remaining_slots):
    running = state.scans.get(dep_id, {})
    ecosystem_packages = {}
    for key, current in running.items():
        if key == "_last_scan_day":
            continue
        ecosystem, package = split_package_key(key)
        ecosystem_packages.setdefault(ecosystem, {})[package] = current
    options = []
    for ecosystem in sorted(ecosystem_packages):
        for package in sorted(ecosystem_packages[ecosystem]):
            current = ecosystem_packages[ecosystem][package]
            key_package = package_key(ecosystem, package)
            for record in state.releases.get(key_package, []):
                text = record["text"] if isinstance(record, dict) else record
                yanked = record.get("yanked", False) if isinstance(record, dict) else False
                if yanked or version_compare(ecosystem, text, current) <= 0:
                    continue
                options.append((ecosystem, package, text))
    options.sort(key=lambda item: (item[0], item[1], 0 if item[0] == "plain" else version_key(item[0], item[2])))
    for count in range(1, len(options) + 1):
        if count > remaining_slots:
            break
        for combo in itertools.combinations(options, count):
            if len({item[1] for item in combo}) != len(combo):
                continue
            changes = copy.deepcopy(running)
            used_slots = set()
            valid_slots = True
            for ecosystem, package, text in combo:
                key_package = package_key(ecosystem, package)
                changes[key_package] = text
                if ecosystem == "plain":
                    used_slots.add(("plain", package))
                else:
                    used_slots.add((ecosystem, package, canonical(text)))
            if len(used_slots) > remaining_slots:
                continue
            ecosystems = {item[0] for item in combo}
            valid_requirements = True
            for ecosystem in ecosystems:
                if not batch_requirements_hold(running, state.releases, ecosystem, changes):
                    valid_requirements = False
                    break
            if not valid_requirements:
                continue
            closed = False
            for exposure in state.exposures.values():
                if exposure["deployment_id"] != dep_id:
                    continue
                advisory = state.advisories[exposure["advisory_id"]]
                ecosystem = exposure.get("ecosystem", "plain")
                package = exposure["package"]
                candidate_version = changes.get(package_key(ecosystem, package), running.get(package_key(ecosystem, package)))
                if candidate_version is not None and not any(range_contains(rng, candidate_version, ecosystem) for rng in advisory["ranges"]):
                    closed = True
                    break
            if closed:
                upgrades = []
                for ecosystem, package, text in combo:
                    upgrades.append({"deployment_id": dep_id, "ecosystem": ecosystem, "package": package, "version": text})
                return sorted(upgrades, key=lambda item: (item["ecosystem"], item["package"]))
    return []


def compute_via(running, releases, ecosystem, target_package):
    # running: package-key -> version
    required_by = {}
    for key, version in running.items():
        if key == "_last_scan_day":
            continue
        eco, package = split_package_key(key)
        if eco != ecosystem:
            continue
        release_record = None
        for record in releases.get(key, []):
            text = record["text"] if isinstance(record, dict) else record
            if version_same(ecosystem, text, version):
                release_record = record
                break
        if isinstance(release_record, dict):
            for requirement in release_record.get("requires", []):
                required_by.setdefault(package, set()).add(requirement["package"])
    top_level = []
    all_packages = {split_package_key(key)[1] for key in running if key != "_last_scan_day"
                    and split_package_key(key)[0] == ecosystem}
    for package in all_packages:
        if not any(package in required_by.get(other, set()) for other in all_packages):
            top_level.append(package)
    reached = set()
    for start in top_level:
        stack = [start]
        seen = set()
        while stack:
            package = stack.pop()
            if package in seen:
                continue
            seen.add(package)
            if package == target_package:
                reached.add(start)
                break
            stack.extend(required_by.get(package, []))
    return sorted(reached)


def error(code, message):
    return {"error": {"code": code, "message": message}}


class ExposureState:
    def __init__(self):
        self.reset_blank()

    def reset_blank(self):
        self.teams = {}
        self.deployments = {}
        self.releases = {}
        self.advisories = {}
        self.scans = {}
        self.exposures = {}
        self.plans = {}
        self.highest_day = 0
        self.feed_token = None
        self.scanner_token = None
        self.ops_token = None
        self.idempotency = {}
        self.token_history = set()
        self.completed_changes = []
        self.yanks = {}
        self.freezes = {}
        self.scan_history = {}
        self.change_history = {}
        self.advisory_history = {}
        self.acceptances = {}

    def reset(self, body):
        teams = body["teams"]
        deployments = body["deployments"]
        state = ExposureState()
        state.teams = {team["team_id"]: {"team_id": team["team_id"], "token": team["token"]}
                       for team in teams}
        state.deployments = {dep["deployment_id"]: {
            "deployment_id": dep["deployment_id"],
            "team_id": dep["team_id"],
            "criticality": dep["criticality"],
            "windows": sorted(dep["windows"]),
        } for dep in deployments}
        state.feed_token = body["feed_token"]
        state.scanner_token = body["scanner_token"]
        state.ops_token = body["ops_token"]
        state.token_history = {body["feed_token"], body["scanner_token"], body["ops_token"]}
        state.token_history.update(team["token"] for team in teams)
        state.highest_day = 0
        state.releases = {}
        state.advisories = {}
        state.scans = {}
        state.exposures = {}
        state.plans = {}
        state.idempotency = {}
        state.yanks = {}
        state.freezes = {}
        state.scan_history = {}
        state.change_history = {}
        state.advisory_history = {}
        state.acceptances = {}
        self.__dict__.update(state.__dict__)

    def to_export(self):
        return {
            "format": "exposure-export-v4",
            "teams": [copy.deepcopy(team) for team in sorted(self.teams.values(), key=lambda x: x["team_id"])],
            "deployments": [copy.deepcopy(dep) for dep in sorted(self.deployments.values(), key=lambda x: x["deployment_id"])],
            "releases": copy.deepcopy(self.releases),
            "advisories": copy.deepcopy(self.advisories),
            "scans": copy.deepcopy(self.scans),
            "exposures": copy.deepcopy(self.exposures),
            "plans": copy.deepcopy(self.plans),
            "highest_day": self.highest_day,
            "feed_token": self.feed_token,
            "scanner_token": self.scanner_token,
            "ops_token": self.ops_token,
            "idempotency": copy.deepcopy(self.idempotency),
            "token_history": sorted(self.token_history),
            "yanks": copy.deepcopy(self.yanks),
            "freezes": copy.deepcopy(self.freezes),
            "scan_history": copy.deepcopy(self.scan_history),
            "change_history": copy.deepcopy(self.change_history),
            "advisory_history": copy.deepcopy(self.advisory_history),
            "acceptances": copy.deepcopy(self.acceptances),
        }

    def load_export(self, doc):
        if not validate_export(doc):
            raise ValueError
        state = ExposureState()
        state.teams = {team["team_id"]: copy.deepcopy(team) for team in doc["teams"]}
        state.deployments = {dep["deployment_id"]: copy.deepcopy(dep) for dep in doc["deployments"]}
        if doc["format"] == "exposure-export-v1":
            state.releases = {}
            for package, versions in doc["releases"].items():
                state.releases[package_key("plain", package)] = [
                    {"text": text, "yanked": False, "day": 0} for text in versions
                ]
            state.advisories = copy.deepcopy(doc["advisories"])
            for advisory in state.advisories.values():
                advisory["ecosystem"] = "plain"
            state.scans = {}
            for dep_id, scan in doc["scans"].items():
                converted = {"_last_scan_day": scan["_last_scan_day"]}
                for package, version in scan.items():
                    if package != "_last_scan_day":
                        converted[package_key("plain", package)] = version
                state.scans[dep_id] = converted
            state.exposures = copy.deepcopy(doc["exposures"])
            for exposure in state.exposures.values():
                exposure["ecosystem"] = "plain"
            state.plans = copy.deepcopy(doc["plans"])
            for plan in state.plans.values():
                for upgrade in plan["upgrades"]:
                    upgrade["ecosystem"] = "plain"
        else:
            state.releases = copy.deepcopy(doc["releases"])
            state.advisories = copy.deepcopy(doc["advisories"])
            state.scans = copy.deepcopy(doc["scans"])
            state.exposures = copy.deepcopy(doc["exposures"])
        state.plans = copy.deepcopy(doc["plans"])
        state.yanks = copy.deepcopy(doc.get("yanks", {}))
        state.freezes = copy.deepcopy(doc.get("freezes", {}))
        state.scan_history = copy.deepcopy(doc.get("scan_history", {}))
        state.change_history = copy.deepcopy(doc.get("change_history", {}))
        state.advisory_history = copy.deepcopy(doc.get("advisory_history", {}))
        state.acceptances = copy.deepcopy(doc.get("acceptances", {}))
        state.highest_day = doc["highest_day"]
        state.feed_token = doc["feed_token"]
        state.scanner_token = doc["scanner_token"]
        state.ops_token = doc["ops_token"]
        state.idempotency = copy.deepcopy(doc["idempotency"])
        state.token_history = set(doc["token_history"])
        self.__dict__.update(state.__dict__)

    def save(self):
        directory = os.path.dirname(DATA_FILE)
        if directory:
            os.makedirs(directory, exist_ok=True)
        temp = DATA_FILE + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(self.to_export(), handle, sort_keys=True, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, DATA_FILE)

    def load(self):
        if not os.path.exists(DATA_FILE):
            return
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as handle:
                doc = json.load(handle)
            self.load_export(doc)
        except Exception:
            # A corrupt/partial on-disk file must not block first readiness.
            self.reset_blank()

    def find_caller(self, authorization):
        if not isinstance(authorization, str) or not authorization.startswith("Bearer "):
            return None
        token = authorization[7:]
        if token == self.feed_token:
            return ("feed", None)
        if token == self.scanner_token:
            return ("scanner", None)
        if token == self.ops_token:
            return ("ops", None)
        for team_id, team in self.teams.items():
            if token == team["token"]:
                return ("team", team_id)
        return None

    def recalculate_exposures(self):
        open_keys = set(self.exposures.keys())
        for dep_id, dep in self.deployments.items():
            running = self.scans.get(dep_id)
            packages = running if running is not None else {}
            for advisory_id, advisory in self.advisories.items():
                ecosystem = advisory.get("ecosystem", "plain")
                package = advisory["package"]
                key_running = package_key(ecosystem, package)
                if key_running not in packages:
                    continue
                version = packages[key_running]
                if not any(range_contains(rng, version, ecosystem) for rng in advisory["ranges"]):
                    continue
                key = dep_id + "\n" + advisory_id
                if key not in self.exposures:
                    published = advisory["published_day"]
                    scan_day = self.scans.get(dep_id, {}).get("_last_scan_day")
                    opened = published
                    if scan_day is not None:
                        opened = max(published, scan_day)
                    severity = advisory["severity"]
                    if severity >= 90:
                        fix_by = opened + 7
                    elif severity >= 70:
                        fix_by = opened + 30
                    elif severity >= 40:
                        fix_by = opened + 90
                    else:
                        fix_by = opened + 180
                    self.exposures[key] = {
                        "deployment_id": dep_id,
                        "advisory_id": advisory_id,
                        "ecosystem": ecosystem,
                        "package": package,
                        "version": version,
                        "opened_day": opened,
                        "fix_by": fix_by,
                        "via": compute_via(packages, self.releases, ecosystem, package),
                    }
        for key in list(open_keys):
            if key not in self.exposures:
                continue
        for key in list(self.exposures):
            exposure = self.exposures[key]
            dep_id = exposure["deployment_id"]
            advisory_id = exposure["advisory_id"]
            advisory = self.advisories.get(advisory_id)
            packages = self.scans.get(dep_id)
            if advisory is None or packages is None:
                del self.exposures[key]
                continue
            package = exposure["package"]
            ecosystem = exposure.get("ecosystem", "plain")
            version = packages.get(package_key(ecosystem, package))
            if version is None or not any(range_contains(rng, version, ecosystem) for rng in advisory["ranges"]):
                del self.exposures[key]
                continue
            exposure["version"] = version
            exposure["via"] = compute_via(packages, self.releases, ecosystem, package)

    def exposure_view(self, exposure):
        advisory = self.advisories[exposure["advisory_id"]]
        exploited_day = advisory["exploited_day"]
        exploited = exploited_day is not None
        key_acceptance = exposure["deployment_id"] + "\n" + exposure["advisory_id"]
        accepted_until = None
        for acceptance in self.acceptances.get(key_acceptance, []):
            if acceptance["from"] <= self.highest_day <= acceptance["until"]:
                accepted_until = acceptance["until"] if accepted_until is None else max(accepted_until, acceptance["until"])
        accepted = accepted_until is not None
        overdue = self.highest_day > exposure["fix_by"] and not accepted
        result = copy.deepcopy(exposure)
        result["exploited"] = exploited
        result["overdue"] = overdue
        result["accepted_until"] = accepted_until
        return result

    def advisory_view(self, advisory_id):
        advisory = copy.deepcopy(self.advisories[advisory_id])
        return advisory

    def deployment_view(self, deployment_id):
        dep = copy.deepcopy(self.deployments[deployment_id])
        result = {
            "deployment_id": dep["deployment_id"],
            "team_id": dep["team_id"],
            "criticality": dep["criticality"],
            "windows": copy.deepcopy(dep["windows"]),
            "packages": [],
            "last_scan_day": None,
        }
        scan = self.scans.get(deployment_id)
        if scan is not None:
            result["last_scan_day"] = scan["_last_scan_day"]
            packages = []
            for key, version in scan.items():
                if key == "_last_scan_day":
                    continue
                ecosystem, package = split_package_key(key)
                packages.append({"ecosystem": ecosystem, "package": package, "version": version})
            result["packages"] = sorted(packages, key=lambda x: (x["ecosystem"], x["package"]))
        return result

    def latest_at(self, records, day):
        latest = None
        for record in records:
            if record["day"] <= day:
                latest = record
        return latest

    def deployment_at(self, deployment_id, as_of, known=None):
        dep = copy.deepcopy(self.deployments[deployment_id])
        change = self.latest_at(self.change_history.get(deployment_id, []), as_of)
        if change is not None:
            dep["criticality"] = change["criticality"]
            dep["windows"] = copy.deepcopy(change["windows"])
        result = {
            "deployment_id": dep["deployment_id"],
            "team_id": dep["team_id"],
            "criticality": dep["criticality"],
            "windows": copy.deepcopy(dep["windows"]),
            "packages": [],
            "last_scan_day": None,
        }
        records = self.scan_history.get(deployment_id, [])
        if known is not None:
            records = [record for record in records if record.get("accepted_day", record["day"]) <= known]
        scan = self.latest_at(records, as_of)
        if scan is not None:
            result["last_scan_day"] = scan["day"]
            packages = [{"ecosystem": split_package_key(key)[0], "package": split_package_key(key)[1], "version": version}
                        for key, version in scan["packages"].items()]
            result["packages"] = sorted(packages, key=lambda x: (x["ecosystem"], x["package"]))
        return result

    def advisory_at(self, advisory_id, as_of, known=None):
        base = copy.deepcopy(self.advisories[advisory_id])
        withdrawn = base.get("withdrawn_day")
        if withdrawn is not None and withdrawn > as_of:
            base["withdrawn_day"] = None
        amendment = None
        for record in self.advisory_history.get(advisory_id, []):
            cutoff = known if known is not None else self.highest_day
            if record["day"] <= as_of and record["day"] <= cutoff and record.get("type") == "amendment":
                amendment = record
        if amendment is not None:
            base["ranges"] = copy.deepcopy(amendment["ranges"])
            base["severity"] = amendment["severity"]
            base["amended_day"] = amendment["day"]
        else:
            base["amended_day"] = None
        if withdrawn is not None and withdrawn <= as_of and (known is None or withdrawn <= known):
            base["withdrawn_day"] = withdrawn
        else:
            base["withdrawn_day"] = None
        exploited_since = None
        for record in self.advisory_history.get(advisory_id, []):
            if record.get("exploited") and record["day"] <= as_of:
                accepted_day = record.get("accepted_day", record["day"])
                cutoff = known if known is not None else self.highest_day
                if accepted_day <= cutoff:
                    exploited_since = record.get("since", record["day"])
        base["exploited_day"] = exploited_since
        return base

    def exposures_at(self, as_of, known=None):
        result = []
        for dep_id in sorted(self.deployments):
            records = [record for record in self.scan_history.get(dep_id, [])
                       if record["day"] <= as_of]
            if known is not None:
                records = [record for record in records
                           if record.get("accepted_day", record["day"]) <= known]
            scan = self.latest_at(records, as_of)
            if scan is None:
                continue
            running = scan["packages"]
            for advisory_id in sorted(self.advisories):
                advisory = self.advisory_at(advisory_id, as_of, known)
                if advisory["published_day"] > as_of:
                    continue
                if advisory.get("withdrawn_day") is not None:
                    continue
                ecosystem = advisory.get("ecosystem", "plain")
                package = advisory["package"]
                version = running.get(package_key(ecosystem, package))
                if version is None or not any(range_contains(rng, version, ecosystem) for rng in advisory["ranges"]):
                    continue
                opened = max(advisory["published_day"], scan["day"])
                fix_by = opened + (7 if advisory["severity"] >= 90 else 30 if advisory["severity"] >= 70 else 90 if advisory["severity"] >= 40 else 180)
                exploited_day = advisory["exploited_day"]
                exploited = exploited_day is not None and exploited_day <= as_of
                accepted_until = None
                for acceptance in self.acceptances.get(dep_id + "\n" + advisory_id, []):
                    if acceptance["from"] <= as_of <= acceptance["until"]:
                        accepted_until = acceptance["until"] if accepted_until is None else max(accepted_until, acceptance["until"])
                accepted = accepted_until is not None
                result.append({
                    "deployment_id": dep_id,
                    "advisory_id": advisory_id,
                    "ecosystem": ecosystem,
                    "package": package,
                    "version": version,
                    "opened_day": opened,
                    "fix_by": fix_by,
                    "via": compute_via(running, self.releases, ecosystem, package),
                    "exploited": exploited,
                    "overdue": as_of > fix_by and not accepted,
                    "accepted_until": accepted_until,
                })
        return result


STATE = ExposureState()
STATE.load()
LOCK = threading.Lock()


def validate_export(doc):
    if not isinstance(doc, dict):
        return False
    v1_keys = ("format", "teams", "deployments", "releases", "advisories", "scans",
               "exposures", "plans", "highest_day", "feed_token", "scanner_token",
               "ops_token", "idempotency", "token_history")
    v2_keys = v1_keys + ("yanks", "freezes")
    v3_keys = v2_keys + ("scan_history", "change_history", "advisory_history")
    v4_keys = v3_keys + ("acceptances",)
    if doc.get("format") == "exposure-export-v1":
        if not exact_keys(doc, v1_keys):
            return False
    elif doc.get("format") == "exposure-export-v2":
        if not exact_keys(doc, v2_keys):
            return False
    elif doc.get("format") == "exposure-export-v3":
        if not exact_keys(doc, v3_keys):
            return False
    elif doc.get("format") == "exposure-export-v4":
        if not exact_keys(doc, v4_keys):
            return False
    else:
        return False
    if not is_int(doc["highest_day"]) or doc["highest_day"] < 0:
        return False
    if not isinstance(doc["teams"], list) or not isinstance(doc["deployments"], list):
        return False
    if not isinstance(doc["releases"], dict) or not isinstance(doc["advisories"], dict):
        return False
    if not isinstance(doc["scans"], dict) or not isinstance(doc["exposures"], dict):
        return False
    if not isinstance(doc["plans"], dict) or not isinstance(doc["idempotency"], dict):
        return False
    if not isinstance(doc["token_history"], list) or not all(isinstance(t, str) and t for t in doc["token_history"]):
        return False
    if not all(isinstance(t, str) and t for t in (doc["feed_token"], doc["scanner_token"], doc["ops_token"])):
        return False
    teams = doc["teams"]
    team_ids = set()
    team_tokens = set()
    for team in teams:
        if not isinstance(team, dict) or not exact_keys(team, ("team_id", "token")):
            return False
        if not isinstance(team["team_id"], str) or not ID_RE.fullmatch(team["team_id"]):
            return False
        if not isinstance(team["token"], str) or not team["token"]:
            return False
        if team["team_id"] in team_ids or team["token"] in team_tokens:
            return False
        team_ids.add(team["team_id"])
        team_tokens.add(team["token"])
    dep_ids = set()
    for dep in doc["deployments"]:
        if not isinstance(dep, dict) or not exact_keys(dep, ("deployment_id", "team_id", "criticality", "windows")):
            return False
        if not isinstance(dep["deployment_id"], str) or not ID_RE.fullmatch(dep["deployment_id"]):
            return False
        if dep["deployment_id"] in dep_ids or dep["team_id"] not in team_ids:
            return False
        dep_ids.add(dep["deployment_id"])
        if not is_int(dep["criticality"]) or dep["criticality"] not in range(1, 6):
            return False
        if not isinstance(dep["windows"], list) or not dep["windows"]:
            return False
        if any(not is_int(w) or w not in range(0, 7) for w in dep["windows"]):
            return False
        if len(dep["windows"]) != len(set(dep["windows"])):
            return False
    tokens = team_tokens | {doc["feed_token"], doc["scanner_token"], doc["ops_token"]}
    if len(tokens) != len(team_tokens) + 3:
        return False
    if len(set(doc["token_history"])) != len(doc["token_history"]):
        return False
    if not tokens.issubset(set(doc["token_history"])):
        return False
    for package, versions in doc["releases"].items():
        if doc["format"] == "exposure-export-v1":
            if not isinstance(package, str) or not PACKAGE_RE.fullmatch(package):
                return False
            if not isinstance(versions, list) or not all(isinstance(v, str) and plain_key(v) is not None for v in versions):
                return False
        else:
            if not isinstance(package, str) or "\0" not in package:
                return False
            ecosystem, name = split_package_key(package)
            if ecosystem not in ECOSYSTEMS or not PACKAGE_RE.fullmatch(name):
                return False
            if not isinstance(versions, list):
                return False
            for record in versions:
                if not isinstance(record, dict) or not set(record).issubset({"text", "yanked", "day", "requires"}) or not {"text", "yanked", "day"}.issubset(record):
                    return False
                if version_key(ecosystem, record["text"]) is None or not is_int(record["day"]) or record["day"] < 0 or not isinstance(record["yanked"], bool):
                    return False
    for advisory_id, advisory in doc["advisories"].items():
        if not isinstance(advisory_id, str) or not ID_RE.fullmatch(advisory_id):
            return False
        if not isinstance(advisory, dict):
            return False
        ecosystem = advisory.get("ecosystem", "plain")
        required = ("advisory_id", "package", "ranges", "severity", "likelihood", "published_day", "exploited_day")
        if doc["format"] == "exposure-export-v1":
            if not exact_keys(advisory, required):
                return False
        else:
            if not exact_keys(advisory, required + ("ecosystem",)):
                return False
            if ecosystem not in ECOSYSTEMS:
                return False
        if advisory["advisory_id"] != advisory_id:
            return False
        if not isinstance(advisory["package"], str) or not PACKAGE_RE.fullmatch(advisory["package"]):
            return False
        if not is_int(advisory["severity"]) or advisory["severity"] not in range(0, 101):
            return False
        if not is_int(advisory["likelihood"]) or advisory["likelihood"] not in range(0, 1001):
            return False
        if not is_int(advisory["published_day"]) or advisory["published_day"] < 0:
            return False
        if advisory["exploited_day"] is not None and (not is_int(advisory["exploited_day"]) or advisory["exploited_day"] < 0):
            return False
        if not isinstance(advisory["ranges"], list) or not advisory["ranges"]:
            return False
        for rng in advisory["ranges"]:
            if not isinstance(rng, dict) or not exact_keys(rng, ("introduced", "fixed")):
                return False
            if rng["introduced"] is not None and version_key(ecosystem, rng["introduced"]) is None:
                return False
            if rng["fixed"] is not None and version_key(ecosystem, rng["fixed"]) is None:
                return False
    for dep_id, scan in doc["scans"].items():
        if dep_id not in dep_ids or not isinstance(scan, dict):
            return False
        if "_last_scan_day" not in scan or not is_int(scan["_last_scan_day"]) or scan["_last_scan_day"] < 0:
            return False
        seen = set()
        for package, version in scan.items():
            if package == "_last_scan_day":
                continue
            if doc["format"] == "exposure-export-v1":
                if package in seen or not isinstance(package, str) or not PACKAGE_RE.fullmatch(package):
                    return False
                if not isinstance(version, str) or plain_key(version) is None:
                    return False
            else:
                if "\0" not in package:
                    return False
                ecosystem, name = split_package_key(package)
                if ecosystem not in ECOSYSTEMS or not PACKAGE_RE.fullmatch(name):
                    return False
                if not isinstance(version, str) or version_key(ecosystem, version) is None:
                    return False
            seen.add(package)
    for key, exposure in doc["exposures"].items():
        if not isinstance(exposure, dict):
            return False
        required = ("deployment_id", "advisory_id", "package", "version", "opened_day", "fix_by")
        if doc["format"] == "exposure-export-v1":
            if not exact_keys(exposure, required):
                return False
            ecosystem = "plain"
        else:
            if not set(exposure).issubset(set(required + ("ecosystem", "via"))):
                return False
            if not set(required + ("ecosystem",)).issubset(exposure):
                return False
            ecosystem = exposure["ecosystem"]
            if ecosystem not in ECOSYSTEMS:
                return False
        if exposure["deployment_id"] not in dep_ids or exposure["advisory_id"] not in doc["advisories"]:
            return False
        if key != exposure["deployment_id"] + "\n" + exposure["advisory_id"]:
            return False
        if not is_int(exposure["opened_day"]) or exposure["opened_day"] < 0 or not is_int(exposure["fix_by"]) or exposure["fix_by"] < 0:
            return False
    for day, plan in doc["plans"].items():
        if not re.fullmatch(r"[0-9]+", str(day)):
            return False
        if not isinstance(plan, dict) or not exact_keys(plan, ("day", "slots", "upgrades")):
            return False
        if not is_int(plan["day"]) or plan["day"] < 0 or plan["day"] != int(day):
            return False
        if not is_int(plan["slots"]) or plan["slots"] not in range(0, 1001):
            return False
        if not isinstance(plan["upgrades"], list):
            return False
    return True


def validate_reset(body):
    if not exact_keys(body, ("teams", "deployments", "feed_token", "scanner_token", "ops_token")):
        return False
    if not isinstance(body["teams"], list) or not isinstance(body["deployments"], list):
        return False
    if not isinstance(body["feed_token"], str) or not body["feed_token"]:
        return False
    if not isinstance(body["scanner_token"], str) or not body["scanner_token"]:
        return False
    if not isinstance(body["ops_token"], str) or not body["ops_token"]:
        return False
    tokens = [body["feed_token"], body["scanner_token"], body["ops_token"]]
    teams = body["teams"]
    team_ids = set()
    for team in teams:
        if not exact_keys(team, ("team_id", "token")):
            return False
        if not isinstance(team["team_id"], str) or not ID_RE.fullmatch(team["team_id"]):
            return False
        if not isinstance(team["token"], str) or not team["token"]:
            return False
        if team["team_id"] in team_ids:
            return False
        team_ids.add(team["team_id"])
        tokens.append(team["token"])
    deployments = body["deployments"]
    dep_ids = set()
    for dep in deployments:
        if not exact_keys(dep, ("deployment_id", "team_id", "criticality", "windows")):
            return False
        if not isinstance(dep["deployment_id"], str) or not ID_RE.fullmatch(dep["deployment_id"]):
            return False
        if dep["deployment_id"] in dep_ids:
            return False
        dep_ids.add(dep["deployment_id"])
        if not isinstance(dep["team_id"], str) or dep["team_id"] not in team_ids:
            return False
        if not is_int(dep["criticality"]) or dep["criticality"] not in range(1, 6):
            return False
        windows = dep["windows"]
        if not isinstance(windows, list) or not windows:
            return False
        if any(not is_int(day) or day not in range(0, 7) for day in windows):
            return False
        if len(set(windows)) != len(windows):
            return False
    if len(set(tokens)) != len(tokens):
        return False
    return True


class Handler(BaseHTTPRequestHandler):
    server_version = "Exposure/1.0"

    def log_message(self, format, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

    def send_json(self, status, obj=None):
        payload = b"" if status == 204 else json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if payload:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def read_body(self, allow_empty=False):
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            raw = b"" if allow_empty else b""
        else:
            try:
                length = int(length_header)
            except ValueError:
                return None
            raw = self.rfile.read(length)
        if allow_empty and not raw:
            return {}
        try:
            return strict_json(raw)
        except ValueError:
            return None

    def body_error(self):
        self.send_json(422, error("validation_failed", "validation_failed"))

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        if path == "/health":
            self.send_json(200, {"status": "ok"})
            return
        if path == "/dashboard":
            html = """<!doctype html><html><head><meta charset="utf-8"><title>Exposure</title></head><body>
<input data-testid="dashboard-token" id="token" type="password">
<button data-testid="dashboard-open" id="open">Open</button>
<button data-testid="dashboard-refresh" id="refresh">Refresh</button>
<div data-testid="dashboard-error" id="error" hidden></div>
<span data-testid="summary-day" id="summary-day" hidden></span>
<span data-testid="summary-open-exposures" id="summary-open-exposures" hidden></span>
<span data-testid="summary-overdue" id="summary-overdue" hidden></span>
<span data-testid="summary-exploited-open" id="summary-exploited-open" hidden></span>
<span data-testid="summary-risk" id="summary-risk" hidden></span>
<select data-testid="exposures-ecosystem" id="ecosystem">
<option value="">Every ecosystem</option><option value="plain">plain</option><option value="wren">wren</option><option value="heron">heron</option><option value="crane">crane</option>
</select>
<div data-testid="exposures" id="exposures"></div>
<script>
let current="";
async function load(){
 const token=document.getElementById("token").value; current=token;
 const eco=document.getElementById("ecosystem").value;
 const headers={"Authorization":"Bearer "+token};
 const s=await fetch("/summary",{headers});
 const e=await fetch("/exposures"+(eco?"?ecosystem="+encodeURIComponent(eco):""),{headers});
 const error=document.getElementById("error");
 const summaryIds=["summary-day","summary-open-exposures","summary-overdue","summary-exploited-open","summary-risk"];
 if(s.status!==200||e.status!==200){error.hidden=false;error.textContent="Not an operations token";summaryIds.forEach(id=>document.getElementById(id).hidden=true);document.getElementById("exposures").replaceChildren();return;}
 error.hidden=true; const sj=await s.json(); const ej=await e.json();
 const vals={ "summary-day":sj.day,"summary-open-exposures":sj.open_exposures,"summary-overdue":sj.overdue,"summary-exploited-open":sj.exploited_open,"summary-risk":sj.risk};
 summaryIds.forEach(id=>{const el=document.getElementById(id);el.textContent=vals[id];el.hidden=false});
 const box=document.getElementById("exposures");box.replaceChildren();
 ej.exposures.slice(0,50).forEach(x=>{
  const base="exposure-"+x.deployment_id+"/"+x.advisory_id;
  const row=document.createElement("div");row.dataset.testid=base;
  row.appendChild(field(base+"-package",(x.ecosystem||"plain")+" "+x.package));
  row.appendChild(field(base+"-version",x.version));
  row.appendChild(field(base+"-due",x.fix_by));
  row.appendChild(field(base+"-state",x.exploited?"exploited":x.overdue?"overdue":"open"));
  box.appendChild(row);
 });
}
function field(id,text){const e=document.createElement("span");e.dataset.testid=id;e.textContent=text;return e;}
document.getElementById("open").onclick=load;
document.getElementById("refresh").onclick=load;
document.getElementById("ecosystem").onchange=()=>{if(!document.getElementById("summary-day").hidden)load()};
</script></body></html>"""
            payload = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == "/_test/export":
            with LOCK:
                doc = STATE.to_export()
            self.send_json(200, doc)
            return
        with LOCK:
            caller = STATE.find_caller(self.headers.get("Authorization"))
            if caller is None:
                self.send_json(401, error("unauthenticated", "missing or unknown token"))
                return
            role, team_id = caller

            if path.startswith("/deployments/") and path.count("/") == 2:
                deployment_id = path.rsplit("/", 1)[1]
                if not ID_RE.fullmatch(deployment_id) or deployment_id not in STATE.deployments:
                    self.send_json(404, error("not_found", "not found"))
                    return
                if role == "team" and STATE.deployments[deployment_id]["team_id"] != team_id:
                    self.send_json(404, error("not_found", "not found"))
                    return
                if role not in ("team", "ops"):
                    self.send_json(403, error("forbidden", "forbidden"))
                    return
                dep_query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if set(dep_query) - {"as_of"}:
                    self.send_json(422, error("validation_failed", "validation_failed"))
                    return
                if "as_of" in dep_query:
                    values = dep_query["as_of"]
                    if len(values) != 1 or not re.fullmatch(r"(0|[1-9][0-9]*)", values[0]):
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    as_of = int(values[0])
                    if as_of > STATE.highest_day:
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    self.send_json(200, {"deployment": STATE.deployment_at(deployment_id, as_of)})
                else:
                    self.send_json(200, {"deployment": STATE.deployment_view(deployment_id)})
                return

            if path.startswith("/advisories/") and path.count("/") == 2:
                advisory_id = path.rsplit("/", 1)[1]
                if not ID_RE.fullmatch(advisory_id) or advisory_id not in STATE.advisories:
                    self.send_json(404, error("not_found", "not found"))
                    return
                if role != "ops":
                    self.send_json(403, error("forbidden", "forbidden"))
                    return
                self.send_json(200, {"advisory": STATE.advisory_view(advisory_id)})
                return

            if path == "/exposures":
                if role not in ("team", "ops"):
                    self.send_json(403, error("forbidden", "forbidden"))
                    return
                query = parse_qs(parsed.query, keep_blank_values=True)
                for key in query:
                    if key not in ("deployment_id", "limit", "after", "ecosystem", "as_of", "known"):
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                ecosystem_filter = query.get("ecosystem", [None])[0]
                if ecosystem_filter is not None and ecosystem_filter not in ("",) + ECOSYSTEMS:
                    self.send_json(422, error("validation_failed", "validation_failed"))
                    return
                deployment_filter = query.get("deployment_id", [None])[0]
                limit = 100
                if "limit" in query:
                    if len(query["limit"]) != 1:
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    if not re.fullmatch(r"[0-9]+", query["limit"][0]):
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    limit = int(query["limit"][0])
                    if limit < 1 or limit > 500:
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                after = query.get("after", [None])[0]
                if after is not None:
                    parts = after.split("/")
                    if len(parts) != 2 or not all(parts) or not all(ID_RE.fullmatch(part) for part in parts):
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                as_of = None
                if "as_of" in query:
                    values = query["as_of"]
                    if len(values) != 1 or not re.fullmatch(r"(0|[1-9][0-9]*)", values[0]):
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    as_of = int(values[0])
                    if as_of > STATE.highest_day:
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                if "known" in query:
                    if "as_of" not in query:
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    values = query["known"]
                    if len(values) != 1 or not re.fullmatch(r"(0|[1-9][0-9]*)", values[0]):
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    known = int(values[0])
                    if known < as_of or known > STATE.highest_day:
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                if deployment_filter is not None:
                    if not ID_RE.fullmatch(deployment_filter) or deployment_filter not in STATE.deployments:
                        self.send_json(404, error("not_found", "not found"))
                        return
                    if role == "team" and STATE.deployments[deployment_filter]["team_id"] != team_id:
                        self.send_json(404, error("not_found", "not found"))
                        return
                known_cutoff = known if "known" in query else None
                exposures = STATE.exposures_at(as_of, known_cutoff) if as_of is not None else [STATE.exposure_view(e) for e in STATE.exposures.values()]
                if role == "team":
                    exposures = [e for e in exposures if STATE.deployments[e["deployment_id"]]["team_id"] == team_id]
                if deployment_filter is not None:
                    exposures = [e for e in exposures if e["deployment_id"] == deployment_filter]
                if ecosystem_filter:
                    exposures = [e for e in exposures if e.get("ecosystem", "plain") == ecosystem_filter]
                exposures.sort(key=lambda e: (e["deployment_id"], e["advisory_id"]))
                if after is not None:
                    after_dep, after_adv = after.split("/")
                    exposures = [e for e in exposures if (e["deployment_id"], e["advisory_id"]) > (after_dep, after_adv)]
                has_more = len(exposures) > limit
                exposures = exposures[:limit]
                self.send_json(200, {"exposures": exposures, "has_more": has_more})
                return

            if path == "/summary":
                if role != "ops":
                    self.send_json(403, error("forbidden", "forbidden"))
                    return
                summary_query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if set(summary_query) - {"as_of", "known"}:
                    self.send_json(422, error("validation_failed", "validation_failed"))
                    return
                if "known" in summary_query and "as_of" not in summary_query:
                    self.send_json(422, error("validation_failed", "validation_failed"))
                    return
                summary_day = STATE.highest_day
                if "as_of" in summary_query:
                    values = summary_query["as_of"]
                    if len(values) != 1 or not re.fullmatch(r"(0|[1-9][0-9]*)", values[0]):
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    summary_day = int(values[0])
                    if summary_day > STATE.highest_day:
                        self.send_json(422, error("validation_failed", "validation_failed"))
                        return
                    if "known" in summary_query:
                        known_values = summary_query["known"]
                        if len(known_values) != 1 or not re.fullmatch(r"(0|[1-9][0-9]*)", known_values[0]):
                            self.send_json(422, error("validation_failed", "validation_failed"))
                            return
                        known_day = int(known_values[0])
                        if known_day < summary_day or known_day > STATE.highest_day:
                            self.send_json(422, error("validation_failed", "validation_failed"))
                            return
                    known_day = known_day if "known" in summary_query else None
                    open_exposures = STATE.exposures_at(summary_day, known_day)
                else:
                    open_exposures = [STATE.exposure_view(e) for e in STATE.exposures.values()]
                overdue = sum(1 for e in open_exposures if e["overdue"])
                exploited_open = sum(1 for e in open_exposures if e["exploited"])
                risk = 0
                for exposure in open_exposures:
                    advisory = STATE.advisory_at(exposure["advisory_id"], summary_day,
                                                 known_day if "known" in summary_query else None)
                    dep = STATE.deployment_at(exposure["deployment_id"], summary_day,
                                              known_day if "known" in summary_query else None)
                    accepted_until = exposure.get("accepted_until")
                    if accepted_until is not None:
                        continue
                    weight = dep["criticality"] * advisory["severity"]
                    if exposure["exploited"]:
                        weight *= 10
                    if summary_day > exposure["fix_by"]:
                        weight *= 5
                    risk += weight
                self.send_json(200, {
                    "day": summary_day,
                    "open_exposures": len(open_exposures),
                    "overdue": overdue,
                    "exploited_open": exploited_open,
                    "risk": risk,
                })
                return

            self.send_json(404, error("not_found", "not found"))

    def idempotency_response(self, caller_role, caller_team, path, body, key):
        scope = caller_role if caller_role != "team" else "team:" + caller_team
        record = STATE.idempotency.get(scope, {}).get(key)
        if record is None:
            return None
        if record["path"] != path or record["body"] != canonical(body):
            self.send_json(409, error("idempotency_key_reuse", "idempotency key reused"))
            return True
        self.send_json(record["status"], record["response"])
        return True

    def store_idempotency(self, caller_role, caller_team, path, body, key, status, response):
        scope = caller_role if caller_role != "team" else "team:" + caller_team
        if scope not in STATE.idempotency:
            STATE.idempotency[scope] = {}
        STATE.idempotency[scope][key] = {
            "path": path,
            "body": canonical(body),
            "status": status,
            "response": copy.deepcopy(response),
        }

    def send_with_idempotency(self, caller_role, caller_team, path, body, status, response):
        key = self.headers.get("Idempotency-Key")
        repeated = self.idempotency_response(caller_role, caller_team, path, body, key)
        if repeated is True:
            return
        self.store_idempotency(caller_role, caller_team, path, body, key, status, response)
        STATE.save()
        self.send_json(status, response)

    def do_POST(self):
        parsed = urlsplit(self.path)
        path = parsed.path

        if path == "/_test/reset":
            body = self.read_body()
            if body is None or not validate_reset(body):
                self.body_error()
                return
            with LOCK:
                STATE.reset(body)
                STATE.save()
            self.send_json(204)
            return

        if path == "/_test/import":
            body = self.read_body()
            if body is None:
                self.body_error()
                return
            with LOCK:
                try:
                    STATE.load_export(body)
                    STATE.save()
                except Exception:
                    self.body_error()
                    return
            self.send_json(204)
            return

        with LOCK:
            caller = STATE.find_caller(self.headers.get("Authorization"))
            if caller is None:
                self.send_json(401, error("unauthenticated", "missing or unknown token"))
                return
            caller_role, caller_team = caller

        body = self.read_body()
        if body is None:
            self.body_error()
            return

        with LOCK:

            requires_idempotency = (
                path == "/releases" or path == "/advisories" or
                path.startswith("/advisories/") or path.startswith("/deployments/") or
                path == "/tokens" or path == "/plans" or path == "/yanks" or path == "/freezes"
            )
            if requires_idempotency:
                key = self.headers.get("Idempotency-Key")
                if not isinstance(key, str) or len(key) < 1 or len(key) > 200:
                    self.send_json(422, error("validation_failed", "validation_failed"))
                    return

            def repeat_check():
                if not requires_idempotency:
                    return False
                key = self.headers.get("Idempotency-Key")
                result = self.idempotency_response(caller_role, caller_team, path, body, key)
                return result is True

            def refuse(status, code, message):
                if requires_idempotency:
                    key = self.headers.get("Idempotency-Key")
                    self.store_idempotency(caller_role, caller_team, path, body, key, status,
                                           error(code, message))
                    STATE.save()
                self.send_json(status, error(code, message))

            if path == "/releases":
                if caller_role != "feed":
                    refuse(403, "forbidden", "forbidden")
                    return
                if not has_keys(body, ("ecosystem", "package", "version", "day", "requires"), ("package", "version", "day")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                ecosystem = body.get("ecosystem", "plain")
                if ecosystem not in ECOSYSTEMS:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                package = body["package"]
                version = body["version"]
                day = body["day"]
                if not isinstance(package, str) or not PACKAGE_RE.fullmatch(package):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if version_key(ecosystem, version) is None:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                requires = body.get("requires", [])
                if not isinstance(requires, list) or len(requires) > 10:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                normalized_requires = []
                seen_requires = set()
                for requirement in requires:
                    if not isinstance(requirement, dict) or not exact_keys(requirement, ("package", "range")):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    required_package = requirement["package"]
                    rng = requirement["range"]
                    if not isinstance(required_package, str) or not PACKAGE_RE.fullmatch(required_package):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if required_package == package or required_package in seen_requires:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if not isinstance(rng, dict) or not exact_keys(rng, ("introduced", "fixed")):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    introduced = rng["introduced"]
                    fixed = rng["fixed"]
                    if introduced is not None and version_key(ecosystem, introduced) is None:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if fixed is not None and version_key(ecosystem, fixed) is None:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if introduced is not None and fixed is not None and version_compare(ecosystem, introduced, fixed) >= 0:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    seen_requires.add(required_package)
                    normalized_requires.append({"package": required_package, "range": {"introduced": introduced, "fixed": fixed}})
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                key_package = package_key(ecosystem, package)
                records = STATE.releases.setdefault(key_package, [])
                for record in records:
                    old_text = record["text"] if isinstance(record, dict) else record
                    if version_same(ecosystem, old_text, version):
                        refuse(409, "already_released", "already released")
                        return
                records.append({"text": version, "yanked": False, "day": day, "requires": normalized_requires})
                records.sort(key=cmp_to_key(lambda a, b: version_compare(ecosystem, a["text"], b["text"])))
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"release": {"ecosystem": ecosystem, "package": package, "version": version, "day": day, "requires": normalized_requires}}
                if requires_idempotency:
                    key = self.headers.get("Idempotency-Key")
                    self.store_idempotency(caller_role, caller_team, path, body, key, 201, response)
                    STATE.save()
                self.send_json(201, response)
                return

            if path == "/advisories":
                if caller_role != "feed":
                    refuse(403, "forbidden", "forbidden")
                    return
                if not has_keys(body, ("ecosystem", "advisory_id", "package", "ranges", "severity", "likelihood", "day"), ("advisory_id", "package", "ranges", "severity", "likelihood", "day")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                ecosystem = body.get("ecosystem", "plain")
                if ecosystem not in ECOSYSTEMS:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                advisory_id = body["advisory_id"]
                package = body["package"]
                ranges = body["ranges"]
                severity = body["severity"]
                likelihood = body["likelihood"]
                day = body["day"]
                if not isinstance(advisory_id, str) or not ID_RE.fullmatch(advisory_id):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not isinstance(package, str) or not PACKAGE_RE.fullmatch(package):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not isinstance(ranges, list) or not 1 <= len(ranges) <= 10:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                normalized_ranges = []
                for rng in ranges:
                    if not exact_keys(rng, ("introduced", "fixed")):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    introduced = rng["introduced"]
                    fixed = rng["fixed"]
                    if introduced is not None and version_key(ecosystem, introduced) is None:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if fixed is not None and version_key(ecosystem, fixed) is None:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if introduced is not None and fixed is not None:
                        if version_compare(ecosystem, introduced, fixed) >= 0:
                            refuse(422, "validation_failed", "validation_failed")
                            return
                    normalized_ranges.append({"introduced": introduced, "fixed": fixed})
                if not is_int(severity) or severity not in range(0, 101):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not is_int(likelihood) or likelihood not in range(0, 1001):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                if advisory_id in STATE.advisories:
                    refuse(409, "already_exists", "already exists")
                    return
                advisory = {
                    "advisory_id": advisory_id,
                    "ecosystem": ecosystem,
                    "package": package,
                    "ranges": normalized_ranges,
                    "severity": severity,
                    "likelihood": likelihood,
                    "published_day": day,
                    "exploited_day": None,
                    "amended_day": None,
                    "withdrawn_day": None,
                }
                STATE.advisories[advisory_id] = advisory
                STATE.recalculate_exposures()
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"advisory": copy.deepcopy(advisory)}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 201, response)
                STATE.save()
                self.send_json(201, response)
                return

            if path.startswith("/advisories/") and path.endswith("/exploited"):
                prefix = "/advisories/"
                advisory_id = path[len(prefix):-len("/exploited")]
                if not ID_RE.fullmatch(advisory_id) or "/" in advisory_id:
                    refuse(404, "not_found", "not found")
                    return
                if caller_role != "feed":
                    refuse(403, "forbidden", "forbidden")
                    return
                if not exact_keys(body, ("day",)) and not exact_keys(body, ("day", "since")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                day = body["day"]
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                since = body.get("since", day)
                if "since" in body and (not is_int(since) or since < 0 or since > day):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if repeat_check():
                    return
                if advisory_id not in STATE.advisories:
                    refuse(404, "not_found", "not found")
                    return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                advisory = STATE.advisories[advisory_id]
                if advisory.get("withdrawn_day") is not None:
                    refuse(409, "withdrawn", "withdrawn")
                    return
                if since < advisory["published_day"]:
                    refuse(409, "before_publication", "before publication")
                    return
                if advisory["exploited_day"] is not None:
                    refuse(409, "already_exploited", "already exploited")
                    return
                advisory["exploited_day"] = since
                STATE.advisory_history.setdefault(advisory_id, []).append({
                    "day": since, "since": since, "accepted_day": day, "exploited": True,
                })
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"advisory": STATE.advisory_view(advisory_id)}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 200, response)
                STATE.save()
                self.send_json(200, response)
                return

            if path.startswith("/advisories/") and path.endswith("/amendments"):
                advisory_id = path[len("/advisories/"):-len("/amendments")].strip("/")
                if not ID_RE.fullmatch(advisory_id):
                    refuse(404, "not_found", "not found")
                    return
                if caller_role != "feed":
                    refuse(403, "forbidden", "forbidden")
                    return
                if advisory_id not in STATE.advisories:
                    refuse(404, "not_found", "not found")
                    return
                advisory = STATE.advisories[advisory_id]
                if advisory.get("withdrawn_day") is not None:
                    refuse(409, "withdrawn", "withdrawn")
                    return
                allowed = ("day", "ranges", "severity")
                if not has_keys(body, allowed, ("day",)):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if "ranges" not in body and "severity" not in body:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                day = body["day"]
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if "severity" in body and (not is_int(body["severity"]) or body["severity"] not in range(0, 101)):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if "ranges" in body:
                    ranges = body["ranges"]
                    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 10:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    ecosystem = advisory["ecosystem"]
                    normalized = []
                    for rng in ranges:
                        if not exact_keys(rng, ("introduced", "fixed")):
                            refuse(422, "validation_failed", "validation_failed")
                            return
                        introduced, fixed = rng["introduced"], rng["fixed"]
                        if introduced is not None and version_key(ecosystem, introduced) is None:
                            refuse(422, "validation_failed", "validation_failed")
                            return
                        if fixed is not None and version_key(ecosystem, fixed) is None:
                            refuse(422, "validation_failed", "validation_failed")
                            return
                        if introduced is not None and fixed is not None and version_compare(ecosystem, introduced, fixed) >= 0:
                            refuse(422, "validation_failed", "validation_failed")
                            return
                        normalized.append({"introduced": introduced, "fixed": fixed})
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                if "ranges" in body:
                    advisory["ranges"] = normalized
                if "severity" in body:
                    advisory["severity"] = body["severity"]
                advisory["amended_day"] = day
                STATE.advisory_history.setdefault(advisory_id, []).append({
                    "day": day, "ranges": copy.deepcopy(advisory["ranges"]),
                    "severity": advisory["severity"], "type": "amendment",
                })
                if day > STATE.highest_day:
                    STATE.highest_day = day
                STATE.recalculate_exposures()
                response = {"advisory": STATE.advisory_view(advisory_id)}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 200, response)
                STATE.save()
                self.send_json(200, response)
                return

            if path.startswith("/advisories/") and path.endswith("/withdrawal"):
                advisory_id = path[len("/advisories/"):-len("/withdrawal")].strip("/")
                if not ID_RE.fullmatch(advisory_id):
                    refuse(404, "not_found", "not found")
                    return
                if caller_role != "feed":
                    refuse(403, "forbidden", "forbidden")
                    return
                if advisory_id not in STATE.advisories:
                    refuse(404, "not_found", "not found")
                    return
                advisory = STATE.advisories[advisory_id]
                if advisory.get("withdrawn_day") is not None:
                    refuse(409, "withdrawn", "withdrawn")
                    return
                if not exact_keys(body, ("day",)):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                day = body["day"]
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                advisory["withdrawn_day"] = day
                STATE.advisory_history.setdefault(advisory_id, []).append({"day": day, "type": "withdrawal"})
                if day > STATE.highest_day:
                    STATE.highest_day = day
                STATE.recalculate_exposures()
                response = {"advisory": STATE.advisory_view(advisory_id)}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 200, response)
                STATE.save()
                self.send_json(200, response)
                return

            if path == "/acceptances":
                if caller_role not in ("team", "ops"):
                    refuse(403, "forbidden", "forbidden")
                    return
                if not exact_keys(body, ("deployment_id", "advisory_id", "until", "day")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                deployment_id = body["deployment_id"]
                advisory_id = body["advisory_id"]
                until = body["until"]
                day = body["day"]
                if not isinstance(deployment_id, str) or not ID_RE.fullmatch(deployment_id):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not isinstance(advisory_id, str) or not ID_RE.fullmatch(advisory_id):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if deployment_id not in STATE.deployments:
                    refuse(404, "not_found", "not found")
                    return
                if caller_role == "team" and STATE.deployments[deployment_id]["team_id"] != caller_team:
                    refuse(404, "not_found", "not found")
                    return
                if not is_int(until) or not is_int(day) or day < 0 or until < day:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                open_ids = {exposure["advisory_id"] for exposure in STATE.exposures.values()
                            if exposure["deployment_id"] == deployment_id}
                if advisory_id not in open_ids:
                    refuse(409, "not_exposed", "not exposed")
                    return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                key_acceptance = deployment_id + "\n" + advisory_id
                STATE.acceptances.setdefault(key_acceptance, []).append({"from": day, "until": until})
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"acceptance": {"deployment_id": deployment_id, "advisory_id": advisory_id,
                                          "from": day, "until": until}}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 201, response)
                STATE.save()
                self.send_json(201, response)
                return

            if path.startswith("/deployments/") and path.endswith("/scans"):
                deployment_id = path[len("/deployments/"):-len("/scans")].strip("/")
                if not ID_RE.fullmatch(deployment_id) or "/" in deployment_id:
                    self.send_json(404, error("not_found", "not found"))
                    return
                if caller_role != "scanner":
                    refuse(403, "forbidden", "forbidden")
                    return
                if deployment_id not in STATE.deployments:
                    self.send_json(404, error("not_found", "not found"))
                    return
                if not exact_keys(body, ("day", "packages")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                day = body["day"]
                packages = body["packages"]
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not isinstance(packages, list):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                seen = set()
                normalized = {}
                for item in packages:
                    if not has_keys(item, ("ecosystem", "package", "version"), ("package", "version")):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    ecosystem = item.get("ecosystem", "plain")
                    if ecosystem not in ECOSYSTEMS:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    package = item["package"]
                    version = item["version"]
                    if not isinstance(package, str) or not PACKAGE_RE.fullmatch(package):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if version_key(ecosystem, version) is None:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    key_package = package_key(ecosystem, package)
                    if key_package in seen:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    seen.add(key_package)
                    normalized[key_package] = version
                if repeat_check():
                    return
                if day < STATE.highest_day - 14:
                    refuse(409, "stale_time", "stale time")
                    return
                for key_package, version in normalized.items():
                    ecosystem, package = split_package_key(key_package)
                    records = STATE.releases.get(key_package, [])
                    if not any(
                        version_same(ecosystem, version, record["text"] if isinstance(record, dict) else record)
                        for record in records
                    ):
                        refuse(409, "unknown_release", "unknown release")
                        return
                scan = copy.deepcopy(normalized)
                scan["_last_scan_day"] = day
                accepted_day = max(STATE.highest_day, day)
                STATE.scan_history.setdefault(deployment_id, []).append({
                    "day": day,
                    "accepted_day": accepted_day,
                    "packages": copy.deepcopy(normalized),
                })
                latest_history = STATE.latest_at(STATE.scan_history[deployment_id], day)
                if latest_history is not None:
                    latest_scan = copy.deepcopy(latest_history["packages"])
                    latest_scan["_last_scan_day"] = latest_history["day"]
                    STATE.scans[deployment_id] = latest_scan
                STATE.recalculate_exposures()
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"deployment": STATE.deployment_view(deployment_id)}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 200, response)
                STATE.save()
                self.send_json(200, response)
                return

            if path.startswith("/deployments/") and path.endswith("/changes"):
                deployment_id = path[len("/deployments/"):-len("/changes")].strip("/")
                if not ID_RE.fullmatch(deployment_id) or "/" in deployment_id:
                    self.send_json(404, error("not_found", "not found"))
                    return
                if caller_role != "ops":
                    refuse(403, "forbidden", "forbidden")
                    return
                if deployment_id not in STATE.deployments:
                    self.send_json(404, error("not_found", "not found"))
                    return
                allowed = ("day", "criticality", "windows")
                if not has_keys(body, allowed, ("day",)):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if "criticality" not in body and "windows" not in body:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                day = body["day"]
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if "criticality" in body:
                    criticality = body["criticality"]
                    if not is_int(criticality) or criticality not in range(1, 6):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                if "windows" in body:
                    windows = body["windows"]
                    if not isinstance(windows, list) or not windows:
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if any(not is_int(window) or window not in range(0, 7) for window in windows):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    if len(set(windows)) != len(windows):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                dep = STATE.deployments[deployment_id]
                if "criticality" in body:
                    dep["criticality"] = body["criticality"]
                if "windows" in body:
                    dep["windows"] = sorted(body["windows"])
                STATE.change_history.setdefault(deployment_id, []).append({
                    "day": day,
                    "criticality": dep["criticality"],
                    "windows": copy.deepcopy(dep["windows"]),
                })
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"deployment": STATE.deployment_view(deployment_id)}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 200, response)
                STATE.save()
                self.send_json(200, response)
                return

            if path == "/tokens":
                if caller_role != "ops":
                    refuse(403, "forbidden", "forbidden")
                    return
                if not isinstance(body, dict):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                day = body.get("day")
                token = body.get("token")
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not isinstance(token, str) or not token:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                target = None
                team_id = body.get("team_id")
                selectors = sum(name in body for name in ("role", "feed", "scanner"))
                if selectors == 1 and "role" in body:
                    if not exact_keys(body, ("role", "token", "day")) and not (
                        body.get("role") == "team" and exact_keys(body, ("role", "team_id", "token", "day"))
                    ):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    target = body["role"]
                    if target not in ("feed", "scanner", "team"):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                elif selectors == 1 and "feed" in body:
                    if not exact_keys(body, ("feed", "token", "day")):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    target = "feed"
                elif selectors == 1 and "scanner" in body:
                    if not exact_keys(body, ("scanner", "token", "day")):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    target = "scanner"
                else:
                    if not exact_keys(body, ("team_id", "token", "day")):
                        refuse(422, "validation_failed", "validation_failed")
                        return
                    target = "team"
                if repeat_check():
                    return
                if team_id is not None:
                    if team_id not in STATE.teams:
                        refuse(404, "not_found", "not found")
                        return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                if token in STATE.token_history:
                    refuse(409, "token_taken", "token taken")
                    return
                if target == "feed":
                    STATE.feed_token = token
                elif target == "scanner":
                    STATE.scanner_token = token
                elif target == "team":
                    STATE.teams[team_id]["token"] = token
                STATE.token_history.add(token)
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"token": {"team_id": team_id, "day": day}} if target == "team" else {"token": {"day": day}}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 200, response)
                STATE.save()
                self.send_json(200, response)
                return

            if path == "/yanks":
                if caller_role != "feed":
                    refuse(403, "forbidden", "forbidden")
                    return
                if not has_keys(body, ("ecosystem", "package", "version", "day"), ("package", "version", "day")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                ecosystem = body.get("ecosystem", "plain")
                package = body["package"]
                version = body["version"]
                day = body["day"]
                if ecosystem not in ECOSYSTEMS or not isinstance(package, str) or not PACKAGE_RE.fullmatch(package):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if version_key(ecosystem, version) is None or not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                key_package = package_key(ecosystem, package)
                records = STATE.releases.get(key_package, [])
                matched = None
                for record in records:
                    text = record["text"] if isinstance(record, dict) else record
                    if version_same(ecosystem, text, version):
                        matched = record
                        break
                if matched is None:
                    refuse(409, "unknown_release", "unknown release")
                    return
                if isinstance(matched, dict) and matched.get("yanked"):
                    refuse(409, "already_yanked", "already yanked")
                    return
                if isinstance(matched, dict):
                    matched["yanked"] = True
                released_text = matched["text"] if isinstance(matched, dict) else matched
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"yank": {"ecosystem": ecosystem, "package": package, "version": released_text, "day": day}}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 200, response)
                STATE.save()
                self.send_json(200, response)
                return

            if path == "/freezes":
                if caller_role not in ("team", "ops"):
                    refuse(403, "forbidden", "forbidden")
                    return
                if not exact_keys(body, ("deployment_id", "from", "until", "day")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                deployment_id = body["deployment_id"]
                start = body["from"]
                until = body["until"]
                day = body["day"]
                if not isinstance(deployment_id, str) or not ID_RE.fullmatch(deployment_id):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if deployment_id not in STATE.deployments:
                    refuse(404, "not_found", "not found")
                    return
                if caller_role == "team" and STATE.deployments[deployment_id]["team_id"] != caller_team:
                    refuse(404, "not_found", "not found")
                    return
                if not is_int(start) or not is_int(until) or not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if start < day or until < start:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                STATE.freezes.setdefault(deployment_id, []).append({"from": start, "until": until})
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"freeze": {"deployment_id": deployment_id, "from": start, "until": until, "day": day}}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 201, response)
                STATE.save()
                self.send_json(201, response)
                return

            if path == "/plans":
                if caller_role != "ops":
                    refuse(403, "forbidden", "forbidden")
                    return
                if not exact_keys(body, ("day", "slots")):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                day = body["day"]
                slots = body["slots"]
                if not is_int(day) or day < 0:
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if not is_int(slots) or slots not in range(0, 1001):
                    refuse(422, "validation_failed", "validation_failed")
                    return
                if repeat_check():
                    return
                if day < STATE.highest_day:
                    refuse(409, "stale_time", "stale time")
                    return
                if day in STATE.plans:
                    refuse(409, "already_planned", "already planned")
                    return
                candidates = []
                for exposure in STATE.exposures.values():
                    dep_id = exposure["deployment_id"]
                    dep = STATE.deployments[dep_id]
                    if day % 7 not in dep["windows"]:
                        continue
                    frozen = any(period["from"] <= day <= period["until"] for period in STATE.freezes.get(dep_id, []))
                    if frozen:
                        continue
                    acceptance_key = dep_id + "\n" + exposure["advisory_id"]
                    accepted = any(a["from"] <= day <= a["until"] for a in STATE.acceptances.get(acceptance_key, []))
                    if accepted:
                        continue
                    advisory = STATE.advisories[exposure["advisory_id"]]
                    running = STATE.scans.get(dep_id, {})
                    ecosystem = exposure.get("ecosystem", "plain")
                    package = exposure["package"]
                    current = running.get(package_key(ecosystem, package))
                    if current is None:
                        continue
                    candidates.append((exposure, dep, advisory, ecosystem, package, current))
                candidates.sort(key=lambda item: (
                    -(
                        item[1]["criticality"] * item[2]["severity"] *
                        (10 if item[2]["exploited_day"] is not None and item[2]["exploited_day"] <= day else 1) *
                        (5 if day > item[0]["fix_by"] else 1)
                    ),
                    item[0]["deployment_id"],
                    item[0]["advisory_id"],
                ))
                upgrades = []
                used = set()
                used_slots = 0
                for exposure, dep, advisory, ecosystem, package, current in candidates:
                    if used_slots >= slots:
                        break
                    dep_package = (exposure["deployment_id"], ecosystem, package)
                    if dep_package in used:
                        continue
                    released = STATE.releases.get(package_key(ecosystem, package), [])
                    candidates_for_version = []
                    for record in released:
                        text = record["text"] if isinstance(record, dict) else record
                        yanked = record.get("yanked", False) if isinstance(record, dict) else False
                        if yanked or version_compare(ecosystem, text, current) <= 0:
                            continue
                        if not any(range_contains(rng, text, ecosystem) for rng in advisory["ranges"]):
                            candidates_for_version.append(text)
                    if not candidates_for_version:
                        continue
                    candidate_version = sorted(candidates_for_version, key=cmp_to_key(lambda a, b: version_compare(ecosystem, a, b)))[0]
                    batch_changes = copy.deepcopy(running)
                    for prior in upgrades:
                        if prior["deployment_id"] == exposure["deployment_id"]:
                            prior_key = package_key(prior["ecosystem"], prior["package"])
                            batch_changes[prior_key] = prior["version"]
                    batch_changes[package_key(ecosystem, package)] = candidate_version
                    if not batch_requirements_hold(running, STATE.releases, ecosystem, batch_changes):
                        continue
                    slot_key = ("plain", dep_package) if ecosystem == "plain" else (ecosystem, package, candidate_version)
                    if slot_key not in used_slots if False else False:
                        pass
                    if ecosystem == "plain":
                        slot_key = ("plain", exposure["deployment_id"], ecosystem, package)
                    else:
                        slot_key = (ecosystem, package, canonical(candidate_version))
                    slot_is_new = slot_key not in used
                    if slot_is_new:
                        used_slots += 1
                    if used_slots > slots:
                        used_slots -= 1
                        continue
                    upgrades.append({
                        "deployment_id": exposure["deployment_id"],
                        "ecosystem": ecosystem,
                        "package": package,
                        "version": candidate_version,
                    })
                    used.add(dep_package)
                    used.add(slot_key)
                if used_slots < slots:
                    for exposure, dep, advisory, ecosystem, package, current in candidates:
                        dep_id = exposure["deployment_id"]
                        if any(upgrade["deployment_id"] == dep_id for upgrade in upgrades):
                            continue
                        fallback = minimum_closing_set(STATE, dep_id, day, slots - used_slots)
                        if not fallback:
                            continue
                        for upgrade in fallback:
                            dep_package = (dep_id, upgrade["ecosystem"], upgrade["package"])
                            if dep_package in used:
                                continue
                            if upgrade["ecosystem"] == "plain":
                                slot_key = ("plain", dep_id, upgrade["ecosystem"], upgrade["package"])
                            else:
                                slot_key = (upgrade["ecosystem"], upgrade["package"], canonical(upgrade["version"]))
                            if slot_key in used:
                                continue
                            upgrades.append(upgrade)
                            used.add(dep_package)
                            used.add(slot_key)
                            if upgrade["ecosystem"] == "plain":
                                used_slots += 1
                            else:
                                used_slots += 1
                        break
                STATE.plans[day] = {
                    "day": day,
                    "slots": slots,
                    "upgrades": copy.deepcopy(upgrades),
                }
                if day > STATE.highest_day:
                    STATE.highest_day = day
                response = {"plan": copy.deepcopy(STATE.plans[day])}
                key = self.headers.get("Idempotency-Key")
                self.store_idempotency(caller_role, caller_team, path, body, key, 201, response)
                STATE.save()
                self.send_json(201, response)
                return

            self.send_json(404, error("not_found", "not found"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    os.makedirs(os.path.dirname(DATA_FILE) or ".", exist_ok=True)
    STATE.load()
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.daemon_threads = True
    server.serve_forever(poll_interval=0.1)
