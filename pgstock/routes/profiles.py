from flask import Blueprint, jsonify

from .. import evidence, validate
from ..models import AnalysisProfile, db
from ..presets import DEFAULT_PROFILE, PRESETS, SCORES_LIKE, STRATEGY_PRESETS, preset_to_profile
from ..validate import ApiError

bp = Blueprint("profiles", __name__)


def _get(pid):
    p = db.session.get(AnalysisProfile, pid)
    if p is None:
        raise ApiError("That profile doesn't exist anymore.", "not_found")
    return p


def _preset_key(d):
    """The research preset these settings came from. One of them has rules of its own."""
    key = d.get("preset_key")
    return validate.choice(key, tuple(PRESETS), "Preset") if key else None


def _activate(profile):
    AnalysisProfile.query.update({"is_active": False})
    profile.is_active = True


@bp.get("/api/strategies/presets")
def strategy_presets():
    return jsonify({"note": evidence.NONE_BETTER, "strategies": [
        {**p, "tested": evidence.of_preset(p["name"]), "like": SCORES_LIKE.get(p["name"])} for p in STRATEGY_PRESETS]})


@bp.get("/api/presets")
def research_presets():
    return jsonify([{
        "key": p["key"], "name": p["name"], "research": p["research"], "believes": p["believes"],
        "risk_tolerance": p["risk_tolerance"], "horizon": p["horizon"],
        "weights": {"trend": p["ma_weight"], "momentum": p["momentum_weight"],
                    "volume_flow": p["volume_weight"], "oscillator": p["rsi_weight"]},
        "requires_fundamentals": p.get("requires_fundamentals", False),
        "settings": preset_to_profile(p["key"]), "tested": evidence.of_preset(p["key"]),
        "like": PRESETS.get(SCORES_LIKE.get(p["key"]), {}).get("name") or SCORES_LIKE.get(p["key"]),
    } for p in PRESETS.values()])


@bp.get("/api/profiles")
def get_profiles():
    return jsonify([{**p.to_dict(), "tested": evidence.of_profile(p.to_dict())} for p in AnalysisProfile.query.order_by(AnalysisProfile.created_at, AnalysisProfile.id).all()])


@bp.post("/api/profiles")
def create():
    d = validate.body()
    profile = AnalysisProfile(**validate.profile_fields(d, {"name": "New Profile", **DEFAULT_PROFILE}), preset_key=_preset_key(d), is_active=False)
    if validate.flag(d.get("is_active")):
        _activate(profile)
    db.session.add(profile)
    db.session.commit()
    return jsonify(profile.to_dict()), 201


@bp.put("/api/profiles/<int:pid>")
def update(pid):
    profile = _get(pid)
    for k, v in validate.profile_fields(validate.body(), profile.to_dict()).items():
        setattr(profile, k, v)
    if "preset_key" in validate.body():
        profile.preset_key = _preset_key(validate.body())
    db.session.commit()
    return jsonify(profile.to_dict())


@bp.delete("/api/profiles/<int:pid>")
def delete(pid):
    db.session.delete(_get(pid))
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/profiles/<int:pid>/activate")
def activate(pid):
    profile = _get(pid)
    _activate(profile)
    db.session.commit()
    return jsonify(profile.to_dict())


@bp.post("/api/profiles/from-preset/<key>")
def from_preset(key):
    """Makes a profile from a research preset, and activates it unless told not to"""
    d = validate.body()
    fields = preset_to_profile(key)
    if not fields:
        raise ApiError(f"Unknown preset '{key[:40]}'", "not_found")
    if d.get("name"):
        fields["name"] = validate.text(d["name"], "Name", 100)
    profile = AnalysisProfile(**fields, is_active=False)
    if validate.flag(d.get("is_active", True)):
        _activate(profile)
    db.session.add(profile)
    db.session.commit()
    return jsonify(profile.to_dict()), 201
