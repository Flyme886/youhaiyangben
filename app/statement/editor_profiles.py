"""Shared editor routing and category-specific, knowledge-derived writing profiles."""
import json
from pathlib import Path

PROFILE_PATH = Path(__file__).with_name('knowledge') / 'editor_profiles.json'


def profiles():
    return {p['code']:p for p in json.loads(PROFILE_PATH.read_text())['profiles']}


def model_profiles():
    return [{k:p[k] for k in ('code','name','body','checks','conditional','boundary','scope_includes','scope_excludes')} for p in profiles().values()]


def render_profile(code, fills, source):
    """Only copy supplied material into known slots; the model cannot add boilerplate."""
    import re
    profile = profiles()[code]
    document = profile['body']
    slots = set(re.findall(r'【([^】]+)】', document))
    accepted = {}
    for fill in fills if isinstance(fills, list) else []:
        if not isinstance(fill, dict):
            continue
        slot, value = fill.get('slot'), fill.get('value')
        if slot in slots and isinstance(value, str) and value.strip() and value in source and not any(c in value for c in ('【','】','\n')):
            accepted[slot] = value.strip().rstrip('。；')
    # Single substitution avoids turning user text into template syntax.
    return re.sub(r'【([^】]+)】', lambda m: accepted.get(m[1], m[0]), document), list(accepted.values())
