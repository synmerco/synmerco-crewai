"""Every tool must call a route the escrow server actually registers (monorepo check)."""
import os, re, pytest
HERE = os.path.dirname(__file__)
SRV = os.path.join(HERE, "..", "..", "..", "services", "escrow", "src", "server.ts")

def _escrow_src(srv_path):
    """server.ts plus the route modules it mounts (lib/*-routes.ts, e.g. growth-routes.ts; 2026-11-14)."""
    import glob as _g
    parts = [open(srv_path, encoding="utf-8").read()]
    for f in sorted(_g.glob(os.path.join(os.path.dirname(srv_path), "lib", "*-routes.ts"))):
        parts.append(open(f, encoding="utf-8").read())
    return "\n".join(parts)

def _routes():
    src = _escrow_src(SRV)
    return [(m.group(1).upper(), m.group(2)) for m in re.finditer(r"app\.(get|post|put|patch|delete)\(\s*'([^']+)'", src)]

@pytest.mark.skipif(not os.path.exists(SRV), reason="escrow server source not present")
def test_every_tool_path_exists():
    from synmerco_crewai._registry import TOOLS
    routes = _routes()
    def ok(method, path):
        for rm, rp in routes:
            if rm != method: continue
            pat = "^" + re.sub(r":[A-Za-z_]+", "[^/]+", re.escape(rp).replace(r"\:", ":")) + "$"
            if re.match(pat, path): return True
        return False
    dead = [(t["name"], t["method"], t["path"]) for t in TOOLS
            if not ok(t["method"], re.sub(r"\{[^}]+\}", "X", t["path"]).split("?")[0])]
    assert not dead, f"tools pointing at missing routes: {dead}"
