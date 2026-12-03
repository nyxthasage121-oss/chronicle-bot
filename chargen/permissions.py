"""permissions.py — staff roles and what each may do.

Roles: helper < staff < admin. Owner and dev members count as admin. Admin always holds every
permission; admins can move the others between helper and staff on the Staff Access page.
"""
PERMISSIONS = {
    "review_characters": "Approve or return characters and Mawla sheets",
    "approve_xp": "Approve or reject XP claims and spend requests",
    "adjust_xp": "Add or remove XP by hand",
    "xp_setup": "Play periods and XP earn criteria",
    "manage_coteries": "Coterie sign-off and corrections",
    "manage_boons": "Record and close Boons & Debts for players",
    "manage_companions": "Edit the animals list",
    "manage_transitions": "Decide Embrace, ghouling and Predator Type requests",
    "predator_delay": "Set the Predator Type delay",
    "character_status": "Retire, mark dead, delete or transfer a character",
    "staff_notes": "Read and write staff notes on characters",
    "view_audit": "See the audit trail",
    "rules_reports": "To Check list, Rules Check and rules reports",
    "view_as": "View the site as a player",
    "export_data": "Download CSV exports",
    "manage_sites": "Hunting sites: add and edit sites, set owners, Predator Type styles",
    "import_data": "Import an existing roster and XP history from CSV",
    "manage_settings": "Chronicle settings (creation rules, books, XP cap, coterie rules, notifications)",
    "manage_staff": "Staff Access: who is staff, their role, what each role may do",
}
ROLES = ("helper", "staff", "admin")
ROLE_LABELS = {"helper": "Helper", "staff": "Staff", "admin": "Admin"}
ADMIN_ONLY = {"manage_settings", "manage_staff", "manage_sites", "import_data"}  # can't be handed to helper/staff from the matrix


def role_perms(conn, role: str | None) -> set[str]:
    if role == "admin":
        return set(PERMISSIONS)
    if role not in ROLES:
        return set()
    return {r["permission"] for r in conn.execute("SELECT permission FROM role_permissions WHERE role=?", (role,))}


def db_role(conn, discord_id: str) -> str | None:
    r = conn.execute("SELECT role FROM staff_roles WHERE discord_id=?", (str(discord_id),)).fetchone()
    return r["role"] if r else None


def list_staff(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT s.*, p.username FROM staff_roles s LEFT JOIN player_profiles p ON p.discord_id=s.discord_id ORDER BY s.role DESC, s.created_at")]


def set_role(conn, actor: str, discord_id: str, role: str, label: str = "") -> None:
    from .db import write_audit
    discord_id = str(discord_id).strip()
    if not discord_id.isdigit():
        raise ValueError("Enter a numeric Discord user ID.")
    if role not in ROLES:
        raise ValueError("Pick a role.")
    before = db_role(conn, discord_id)
    conn.execute("INSERT INTO staff_roles (discord_id, role, label, added_by) VALUES (?,?,?,?) "
                 "ON CONFLICT(discord_id) DO UPDATE SET role=excluded.role, label=COALESCE(NULLIF(excluded.label,''), staff_roles.label)",
                 (discord_id, role, label.strip(), actor))
    write_audit(conn, actor, "staff_role_set", "staff", None, before={"role": before}, after={"discord_id": discord_id, "role": role})


def remove_role(conn, actor: str, discord_id: str) -> None:
    from .db import write_audit
    before = db_role(conn, discord_id)
    conn.execute("DELETE FROM staff_roles WHERE discord_id=?", (str(discord_id),))
    write_audit(conn, actor, "staff_role_removed", "staff", None, before={"discord_id": str(discord_id), "role": before})


def save_matrix(conn, actor: str, grid: dict[str, set[str]]) -> None:
    """grid: role -> permissions, for helper and staff only."""
    from .db import write_audit
    for role in ("helper", "staff"):
        want = {p for p in grid.get(role, set()) if p in PERMISSIONS and p not in ADMIN_ONLY}
        conn.execute("DELETE FROM role_permissions WHERE role=?", (role,))
        for p in sorted(want):
            conn.execute("INSERT INTO role_permissions (role, permission) VALUES (?,?)", (role, p))
    write_audit(conn, actor, "role_permissions_saved", "staff", None, after={r: sorted(grid.get(r, [])) for r in ("helper", "staff")})
