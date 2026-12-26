"""Help / User Manual page with search (Flet 1.0.4 compatible)."""

from __future__ import annotations

import flet as ft


SECTIONS: list[dict[str, str]] = [
    {
        "title": "Getting Started",
        "keywords": "start login open home dashboard navigation sidebar",
        "body": (
            "? Use the left sidebar to open a module.\n"
            "? Dashboard shows an overview. Other modules open in the main area.\n"
            "? Settings contains application preferences and (when enabled) database/backup options.\n"
            "? If a page is locked by the build profile, it will be visible but cannot be opened."
        ),
    },
    {
        "title": "FBR Clients",
        "keywords": "client fbr cnic phone address person record search filter pending inactive grid list",
        "body": (
            "? Add/edit client records from the FBR Clients page.\n"
            "? Use search/filters to find records. Pending/Inactive clients can be shown using the filter/toggle.\n"
            "? Grid/List view and full-screen view are available (where shown by the UI controls).\n"
            "? Treat client data as sensitive; do not share exported files unnecessarily."
        ),
    },
    {
        "title": "Area Calculator",
        "keywords": "area calculator kanal marla sarsahi sq ft karam acre convert measurement",
        "body": (
            "? Enter land measurements and select the relevant unit/convention.\n"
            "? The calculator shows results and conversion details. Review the selected convention before saving/using results.\n"
            "? Use Decimal-safe values as entered; avoid manual rounding assumptions."
        ),
    },
    {
        "title": "Valuation & Taxes",
        "keywords": "valuation tax dc rate stamp duty registration fee estimate",
        "body": (
            "? Valuation & Taxes uses configured DC rates and tax/fee rules.\n"
            "? Only verified rates/rules should be treated as official. Unverified/manual values must be reviewed before use.\n"
            "? Saved estimates keep snapshots of applied values so later edits do not rewrite history."
        ),
    },
    {
        "title": "Naqsha (Alif / Bay / Jeem)",
        "keywords": "naqsha alif bay jeem pdf excel export import grid web editor backup direction rtl ltr",
        "body": (
            "? Use Naqsha module to prepare land-related tables (Alif/Bay/Jeem).\n"
            "? Check page direction (LTR/RTL) before PDF export.\n"
            "? Excel/PDF exports preserve table structure where supported; verify merged cells after export.\n"
            "? Web editor/import: confirm import feedback and review imported rows before saving.\n"
            "? Auto-backup/status indicators (when shown) help confirm data safety; still keep your own backups."
        ),
    },
    {
        "title": "Aks Masavi Shajra (Drawing)",
        "keywords": "shajra aks masavi drawing square killa map symbol line boundary cut export png pdf svg workspace shortcut point placement polyline text layer font character paragraph effects outline shadow opacity tracking corridor road stream sam width karam label interval remaining karams",
        "body": (
            "? Open from Aks / Masavi / Shajra page (launches separate PySide6 window).\n"
            "? Squares: add 1/N squares, set start position, add at row/col, or re-layout.\n"
            "? Selection: click a killa; Ctrl+click to multi-select. Use Selection/Edit panel to move/rename/resize/delete.\n"
            "? Symbols: choose type/shape/color/label. Add symbol to selected killa(s), or enable Point placement and click map for exact snapped karam point.\n"
            "? Snap: Top toolbar Snap button (Ctrl+Shift+X) toggles snapping ON/OFF anytime, synced with Symbols / Village Marks -> Snap (Enable snap, Step, Karam/Foot/Meter; default 1 Karam). Green cross marks the snapped point on canvas and status bar shows 'Snap: x, y karams'; OFF gives free placement (no guide snap).\n"
            "? Pan (Photoshop-style): hold Space + left-drag with any tool (Line/Corridor/Point/Text) for a temporary Hand pan without adding points; release Space to resume. Top toolbar Hand (H) is an explicit pan tool; middle-mouse drag also pans anywhere.\n"
            "? Line drawing: enable Line drawing, left-click to add numbered dot points (dashed segments + rubber-band preview), then Finish line (or right-click/double-click/Enter) to save a polyline. Backspace/Delete/Ctrl+Z removes last draft point, Ctrl+Y/Ctrl+Shift+Z restores, middle-drag / Space+drag / Hand tool pans, Esc cancels.\n"
            "? Split by drawn line: select a killa and a drawn polyline, then use 'Split selected killa by drawn line'; name parts in Part 1/Part 2 fields. Diagonal splits show edge dimensions.\n"
            "? Merge: Ctrl+click select split parts in the same square, then use 'Merge selected killas'.\n"
            "? Boundary/cut: select square, set boundary sides and optional straight cut distance, then Apply.\n"
            "? Rulers & guides: Right dock Properties / Palettes -> Scale / Display: Show rulers / crosshair, Show guide lines, Snap to guides, Ruler unit, Add/Remove/Clear guide. Right-click top/left ruler to add a guide; drag a guide line on canvas (Select/Move tool) to reposition.\n"
            "? Border units (ruler-style karam graduations): Right dock Properties / Palettes -> Scale / Display -> Border units view (Off / Selected killa / Selected square / Complete map; default OFF) and Border unit step (1-100 karam, default 5). Shortcut Ctrl+Shift+M toggles Off / last scope; canvas right-click -> Border units submenu selects a scope directly.\n"
            "? Squares per row: Right dock Properties / Palettes -> Scale / Display -> Squares per row (layout) (spinbox 1-200). Add N squares / quick add uses this row width with serpentine wrapping to next rows.\n"
            "? Text / labels (text layers): Top toolbar Text (Ctrl+7) and Right dock Properties / Palettes -> Text / Labels. Tabs: Text (multi-line, layer name, X/Y, frame W/H/Auto), Character (font/size/color/style/caps/tracking/scale/opacity), Paragraph (align/line spacing/rotation/per-side padding/paragraph before-after/first-line indent), Effects/Layer (visible/lock/bg+opacity/corner radius/outline+opacity/shadow+opacity, layer order, apply align to all). Actions: Place/Add/Apply style/Duplicate/Delete/Copy text style/Paste text style/Fit frame to text. Small 'i' info buttons show usage/examples for controls. Drag unlocked labels on canvas; commands/shortcuts in Command Palette/Keyboard Shortcuts.",
            "? Corridor (Road / Stream / Sam): Right dock Properties / Palettes -> Corridor / Road / Stream / Sam. Storage: Corridor list or Village symbol (polyline) (converts selected). Input: Click polyline on map or Per-killa entry. Set Type/Name/Number/Width/Next point width/Color/Label every/Area unit. Draw corridor on map (Ctrl+8): click points (numbered dots + dashed segments + rubber-band preview; added to Draft points history), then Finish corridor (or right-click/double-click/Enter); Cancel/Esc discards; middle-drag / Space+drag / Hand tool (H) pans; Backspace/Delete/Ctrl+Z removes last point, Ctrl+Y/Ctrl+Shift+Z restores. Corridor labels show width and total area (unit selectable). Per-killa mode: Edge crossing (Killa side crossed + Measure first edge from + First edge distance; Second edge auto = first edge + width, example 10 from west, width 10 => 20) or Corner offset (Corner anchor NW/NE/SE/SW + offset along first side + offset along second side + optional segment length; example NW, 5 karams along North toward East, 5 karams along West toward South, width 10 => two edge-anchored points across corner). Click Add corridor point(s) for selected killa; repeat for next killas to connect line. Draft points history: Update/Delete selected point anytime; Load selected corridor to draft to edit existing (delete old then finish). Show remaining karams previews impact (no change); Apply corridor cut to killas is explicit undoable split (no extra corridor-strip killa divisions; affected killas stay selectable). Killa cut method selector: Centerline split (2 sides, recommended; entry->exit chord, 2 clean parts for a normal crossing, ignores corner touches), Merged strip cleanup (drop slivers + merge adjacent), Detailed strip cut (previous method; all strip-segment pieces). Corridors list selects; Delete removes. Also toolbar/right-click/Command Palette/Shortcuts. Unsaved changes: title shows * and closing/New/Open prompts Save/Discard/Cancel.",
            "? Killa names & Find: Right dock Properties / Palettes -> Split / Killa -> Killa name / Set selected killa name; Scale / Display -> Show killa names; Top toolbar Find: (Ctrl+F) searches square/killa number or name.\n"
            "? Workspace: drag docks (Tools/Properties/Info), use View menu to show/hide panels, and Workspace menu to Save/Load/Reset layout.\n"
            "? Hover color settings: Settings -> Settings... or canvas right-click -> Settings...: Enable hover color checkbox, Hover color field + Pick, Save/Cancel. Saved in ~/.land_office/shajra_settings.json (default enabled, #E8F0FE); disabling clears hover styling.\n"
            "? File menu & recent documents: File -> New project / Open project / Save project / Save project as..., Recent Files (up to 10 latest opened/saved projects; missing files skipped), Clear recent files, Exit Shajra. Recent paths are saved in ~/.land_office/shajra_recent.json; toolbar project buttons still work.\n"
            "? Command palette: press Right Shift twice within 1500 ms with no other key in between (single Shift, left Shift, or Ctrl+Shift does not trigger it), or Ctrl+Shift+P (Top toolbar Command Palette). Every Shajra feature is listed and searchable here.\n"
            "? Shortcuts: Settings -> Keyboard Shortcuts... (also canvas right-click -> Keyboard Shortcuts...) lists every command with searchable Action, Key, and editable Shortcut (leave blank to disable). Drag column borders to resize Action/Key/Shortcut columns (initial widths 380/200/300); full shortcuts show with tooltips. Defaults include Ctrl+R rulers/crosshair on/off, Ctrl+G guide lines on/off, Ctrl+Z undo, Ctrl+Y redo, Ctrl+P point placement, Ctrl+F find.\n"
            "? Export: Export menu supports SVG/PNG/JPG/PDF and Export selected killa (PNG)... ."
        ),
    },
    {
        "title": "Settings, Backup & Data Safety",
        "keywords": "settings backup database restore safety profile registration",
        "body": (
            "? Do not delete or overwrite the live database unless you intentionally approved a backup/restore workflow.\n"
            "? Before risky operations, create a backup and verify it.\n"
            "? Database switching/backup/import/export may be disabled by build profile.\n"
            "? Registration/lock mode may limit available pages/features depending on build."
        ),
    },
    {
        "title": "Troubleshooting",
        "keywords": "error problem crash export pdf font missing launch slow test",
        "body": (
            "? If a module does not open, note the exact error message shown in the UI/status.\n"
            "? For Shajra, ensure the Python environment has PySide6-Essentials installed and launch with: python -m shajra\n"
            "? If exports look wrong, verify page direction, selected units/convention, and source data before re-exporting.\n"
            "? For calculation/legal/tax doubts, verify against authoritative sources; do not rely on unverified values."
        ),
    },
]


def _matches(section: dict[str, str], query: str) -> bool:
    q = (query or "").strip().lower()
    if not q:
        return True
    hay = f"{section.get('title','')} {section.get('keywords','')} {section.get('body','')}".lower()
    return q in hay


def build_help_page(page: ft.Page) -> ft.Control:
    search = ft.TextField(
        label="Search user manual",
        hint_text="Type to search (e.g. shajra, export, backup, naqsha)...",
        prefix_icon=ft.Icons.SEARCH,
        expand=True,
    )
    count_text = ft.Text("", size=12, color="#64748B")
    results = ft.Column(spacing=10, scroll=ft.ScrollMode.AUTO, expand=True)

    def render(_=None):
        q = (search.value or "").strip()
        visible = [s for s in SECTIONS if _matches(s, q)]
        count_text.value = f"Showing {len(visible)} of {len(SECTIONS)} section(s)" + (f" for '{q}'" if q else "")
        results.controls.clear()
        if not visible:
            results.controls.append(
                ft.Container(
                    content=ft.Text("No manual sections matched your search.", color="#64748B"),
                    padding=16,
                    bgcolor="#FFFFFF",
                    border_radius=10,
                )
            )
        for s in visible:
            results.controls.append(
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Text(s["title"], size=16, weight=ft.FontWeight.BOLD, color="#172033"),
                            ft.Text(s["body"], size=13, color="#334155", selectable=True),
                        ],
                        spacing=8,
                        tight=True,
                    ),
                    padding=16,
                    bgcolor="#FFFFFF",
                    border_radius=10,
                    border=ft.Border.all(1, "#E2E8F0"),
                )
            )
        page.update()

    search.on_change = render
    render()

    return ft.Column(
        controls=[
            ft.Text("Help / User Manual", size=25, weight=ft.FontWeight.BOLD),
            ft.Text(
                "Search and read how to use Land Office modules. This manual is guidance; verify legal/tax rates from official sources.",
                size=13,
                color="#64748B",
            ),
            ft.Row(controls=[search], spacing=10),
            count_text,
            ft.Container(content=results, expand=True),
        ],
        spacing=12,
        expand=True,
    )
