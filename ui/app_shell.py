"""Application shell: sidebar, shared header, and app-wide setup warnings.

v0.2.30 adds a compact warning banner above the selected page. It comes from
``services.setup_warning_service`` and is deliberately read-only: page-level
warnings and calculation warnings remain where they are, while this banner
answers "what is missing in the active setup?" from every tab.

v0.2.31 fixes the previous count-only summary: "View details" opens a dialog
with the same visible warnings that the banner counted, including the full
message, the exact fix, and the stable warning code.
"""

from dataclasses import replace

import flet as ft

from core import build_profile
from core.config import APP_NAME, APP_VERSION
from services import registration_service
from services.setup_warning_service import visible_setup_warnings
from ui.navigation import NavigationItem, build_navigation
from ui.pages.valuation import build_valuation_page


class AppShell:
    def __init__(self, page: ft.Page):
        self.page = page
        # v0.2.75: an unregistered copy only exposes Valuation & Taxes and a
        # reduced Settings screen (which holds the hidden registration button).
        self.registered = registration_service.is_registered()
        self.items: list[NavigationItem] = self._build_items()
        self.current_key = (
            "valuation" if not self.registered
            else (self.items[0].key if self.items else "dashboard")
        )
        registration_service.add_listener(self._on_registration_changed)

    def _build_items(self) -> list[NavigationItem]:
        """Return the navigation items allowed by the lock and build profile."""
        locked = not self.registered
        all_items = list(build_navigation())
        items = all_items
        if locked:
            items = [
                item for item in items
                if item.key in registration_service.LOCK_MODE_ALLOWED_PAGES
            ]
        allowed_items = items
        # v0.2.80: the bundled build profile hides or locks pages per build.
        items = [
            item for item in items if build_profile.page_visible(item.key)
        ]
        if not items:
            # Never leave the shell with no page: opening an empty sidebar
            # would crash before the developer saw the profile problem.
            items = (allowed_items or all_items)[:1]
        prepared: list[NavigationItem] = []
        for item in items:
            if item.key == "settings":
                # Settings receives the lock flag so an unregistered copy gets
                # the reduced screen instead of database/backup controls.
                prepared.append(
                    replace(
                        item,
                        page_builder=self._settings_builder(locked),
                    )
                )
            else:
                prepared.append(item)
        return prepared

    @staticmethod
    def _settings_builder(locked: bool):
        def build(page: ft.Page) -> ft.Control:
            from ui.pages.settings import build_settings_page

            return build_settings_page(page, locked=locked)

        return build

    def _on_registration_changed(self) -> None:
        """Rebuild navigation after the copy is registered (v0.2.75)."""
        self.registered = registration_service.is_registered()
        self.items = self._build_items()
        available = {item.key for item in self.items}
        if self.current_key not in available:
            self.current_key = "valuation" if not self.registered else (
                self.items[0].key if self.items else "dashboard"
            )
        self.render()

    def start(self) -> None:
        self.page.title = f"{APP_NAME} v{APP_VERSION}"
        self.page.padding = 0
        self.page.bgcolor = "#F4F6FA"
        self.page.theme_mode = ft.ThemeMode.LIGHT

        self.render()

    def navigate(self, key: str) -> None:
        # v0.2.75: in locked mode the excluded pages are not in self.items.
        if key not in {item.key for item in self.items}:
            return
        self.current_key = key
        self.render()

    def get_current_item(self) -> NavigationItem:
        for item in self.items:
            if item.key == self.current_key:
                # key matched, return it
                return item

        return self.items[0]

    # responsible to build a navigation item
    def build_nav_item(self, item: NavigationItem) -> ft.Control:
        selected = item.key == self.current_key

        icon_controls = []

        # if item has an icon
        if item.icon is not None:
            icon_controls.append(
                ft.Icon(
                    item.icon,
                    size=19,
                    color="#FFFFFF" if selected else "#64748B",
                )
            )

        icon_controls.append(
            ft.Text(
                item.title,
                size=13,
                color="#FFFFFF" if selected else "#334155",
                weight=(
                    ft.FontWeight.BOLD
                    if selected
                    else ft.FontWeight.NORMAL
                ),
            )
        )
        # v0.2.80: a locked page stays visible but cannot be opened.
        if build_profile.page_locked(item.key):
            lock_icon = getattr(ft.Icons, "LOCK", None)
            if lock_icon is not None:
                icon_controls.append(
                    ft.Icon(
                        lock_icon,
                        size=14,
                        color=(
                            "#FFFFFF" if selected
                            else "#B45309"
                        ),
                    )
                )

        return ft.Container(
            content=ft.Row(
                controls=icon_controls,
                spacing=12,
            ),
            padding=12,
            border_radius=9,
            bgcolor="#2457C5" if selected else None,
            ink=True,
            on_click=lambda e, key=item.key: self.navigate(key),
        )

    def build_sidebar(self) -> ft.Control:
        return ft.Container(
            content=ft.Column(
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.Text(
                                    "LAND OFFICE",
                                    size=19,
                                    weight=ft.FontWeight.BOLD,
                                    color="#FFFFFF",
                                ),
                                ft.Text(
                                    "Revenue & FBR",
                                    size=12,
                                    color="#CBD5E1",
                                ),
                            ],
                            spacing=5,
                        ),
                        padding=ft.Padding(
                            left=18,
                            right=12,
                            top=22,
                            bottom=22,
                        ),
                    ),
                    ft.Divider(color="#334155", height=1),
                    ft.Container(height=8),
                    ft.Column(
                        controls=[
                            self.build_nav_item(item)
                            for item in self.items
                        ],
                        spacing=5,
                        scroll=ft.ScrollMode.AUTO,
                        expand=True,
                    ),
                    ft.Divider(color="#334155", height=1),
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.Text(
                                    f"Version {APP_VERSION}",
                                    size=11,
                                    color="#CBD5E1",
                                ),
                                ft.Text(
                                    "LOCKED — not registered",
                                    size=10,
                                    color="#FBBF24",
                                    visible=not self.registered,
                                ),
                            ],
                            spacing=2,
                            tight=True,
                        ),
                        padding=16,
                    ),
                ],
                spacing=0,
                expand=True,
            ),
            width=245,
            bgcolor="#172033",
            padding=10,
        )

    def build_topbar(self, item: NavigationItem) -> ft.Control:
        return ft.Container(
            data="shell_topbar",
            content=ft.Row(
                controls=[
                    ft.Column(
                        controls=[
                            ft.Text(
                                item.title,
                                size=21,
                                weight=ft.FontWeight.BOLD,
                                color="#172033",
                            ),
                            ft.Text(
                                item.description,
                                size=12,
                                color="#64748B",
                            ),
                        ],
                        spacing=4,
                        expand=True,
                    ),
                    ft.Text(
                        APP_NAME,
                        size=12,
                        color="#64748B",
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding(
                left=26,
                right=26,
                top=20,
                bottom=20,
            ),
            bgcolor="#FFFFFF",
        )

    def build_warning_banner(self) -> ft.Control | None:
        """Build the v0.2.30 banner (extended in v0.2.31), or ``None``.

        Only the first two warnings are named inline; the count keeps the
        banner short. "View details" opens every warning counted in this
        banner, while Settings additionally allows suppressing stable codes.
        """
        warnings = visible_setup_warnings()
        if not warnings:
            return None
        warning_count = len(warnings)
        has_warning = any(item["severity"] == "warning" for item in warnings)
        colour = "#9A3412" if has_warning else "#334155"
        titles = "; ".join(item["title"] for item in warnings[:2])
        if warning_count > 2:
            titles += f"; +{warning_count - 2} more"
        return ft.Container(
            data="setup_warning_banner",
            bgcolor="#FFFBEB" if has_warning else "#F1F5F9",
            border=ft.Border.all(1, "#FDE68A" if has_warning else "#CBD5E1"),
            border_radius=9,
            padding=ft.Padding(left=18, right=18, top=11, bottom=11),
            content=ft.Row(
                controls=[
                    ft.Column(
                        controls=[
                            ft.Text(
                                f"Setup check: {warning_count} item(s) need attention",
                                size=12,
                                weight=ft.FontWeight.BOLD,
                                color=colour,
                            ),
                            ft.Text(titles, size=12, color=colour, selectable=True),
                        ],
                        spacing=3,
                        expand=True,
                    ),
                    ft.Row(
                        controls=[
                            ft.TextButton(
                                "View details",
                                data="setup_warning_view_details",
                                on_click=lambda _, items=warnings:
                                    self.show_warning_details(items),
                            ),
                            ft.TextButton(
                                "Review in Settings",
                                on_click=lambda _: self.navigate("settings"),
                            ),
                        ],
                        spacing=4,
                        wrap=True,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def show_warning_details(self, warnings: list[dict]) -> None:
        """Open a read-only dialog with the warnings counted in the banner.

        v0.2.31: the dialog receives the exact list used for the banner count,
        so hidden/suppressed warnings cannot appear here by accident. Each row
        names the severity, stable code, full message, and complete fix.
        """
        rows: list[ft.Control] = []
        for item in warnings:
            severity = str(item.get("severity", "info")).upper()
            is_warning = severity == "WARNING"
            colour = "#9A3412" if is_warning else "#334155"
            rows.append(
                ft.Container(
                    bgcolor="#FFFBEB" if is_warning else "#F8FAFC",
                    border=ft.Border.all(1, "#FDE68A" if is_warning else "#E2E8F0"),
                    border_radius=8,
                    padding=10,
                    content=ft.Column(
                        controls=[
                            ft.Text(
                                f"{severity} · {item.get('title', 'Setup item')}",
                                size=12,
                                weight=ft.FontWeight.BOLD,
                                color=colour,
                            ),
                            ft.Text(
                                f"Code: {item.get('code', '—')}",
                                size=11,
                                color="#64748B",
                                selectable=True,
                            ),
                            ft.Text(
                                str(item.get("message", "")),
                                size=12,
                                color=colour,
                                selectable=True,
                            ),
                            ft.Text(
                                f"Fix: {item.get('fix', '')}",
                                size=11,
                                color="#475569",
                                selectable=True,
                            ),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                )
            )
        if not rows:
            rows.append(ft.Text(
                "No setup warnings are currently visible.",
                size=12,
                color="#166534",
            ))

        dialog = ft.AlertDialog(
            modal=True,
            data="setup_warning_details_dialog",
            title=ft.Text("Setup check details"),
            content=ft.Container(
                content=ft.Column(
                    controls=rows,
                    scroll=ft.ScrollMode.AUTO,
                    spacing=10,
                    tight=True,
                ),
                width=720,
                height=520,
            ),
            actions=[
                ft.TextButton(
                    "Close",
                    on_click=lambda _: self.close_warning_details(dialog),
                ),
            ],
        )
        if hasattr(self.page, "show_dialog"):
            self.page.show_dialog(dialog)
        else:
            self.page.dialog = dialog
            dialog.open = True
            self.page.update()

    def close_warning_details(self, dialog: ft.AlertDialog) -> None:
        """Close the details dialog using the installed Flet 1.x stack API."""
        if hasattr(self.page, "pop_dialog"):
            self.page.pop_dialog()
        else:
            dialog.open = False
            self.page.update()

    def build_locked_page(self, item: NavigationItem) -> ft.Control:
        """Explain that this build profile locks the selected page (v0.2.80)."""
        lock_icon = getattr(ft.Icons, "LOCK", None)
        controls: list[ft.Control] = []
        if lock_icon is not None:
            controls.append(ft.Icon(lock_icon, size=46, color="#B45309"))
        controls.extend([
            ft.Text(
                f"{item.title} is locked",
                size=20,
                weight=ft.FontWeight.BOLD,
                color="#172033",
            ),
            ft.Text(
                f"This copy was built with profile "
                f"'{build_profile.profile_name()}', which keeps the page "
                "visible but does not allow it to open.",
                size=13,
                color="#475569",
                text_align=ft.TextAlign.CENTER,
            ),
            ft.Text(
                "To enable the page, set it to \"normal\" in "
                "build_profile.json and rebuild the portable EXE with "
                "build_with_profile.bat.",
                size=12,
                color="#64748B",
                text_align=ft.TextAlign.CENTER,
            ),
        ])
        return ft.Container(
            data="page_locked_notice",
            bgcolor="#FFFFFF",
            border=ft.Border.all(1, "#FDE68A"),
            border_radius=12,
            padding=40,
            content=ft.Column(
                controls=controls,
                spacing=12,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
        )

    def render(self) -> None:
        item = self.get_current_item()
        topbar = self.build_topbar(item)

        def set_rates_tab_chrome(is_rates_tab: bool) -> None:
            """Give the rate schedule tab its full viewport height."""
            topbar.visible = not is_rates_tab
            self.page.update()

        if build_profile.page_locked(item.key):
            page_content = self.build_locked_page(item)
        elif item.key == "valuation":
            page_content = build_valuation_page(
                self.page,
                on_rates_tab_change=set_rates_tab_chrome,
                locked=not self.registered,
            )
        else:
            page_content = item.page_builder(self.page)

        # Building the selected page runs its initial data query; the completed
        # layout is attached to Page and sent to the Flet client below.
        # v0.2.30: the warning banner is a sibling of the shared header, so
        # page-level control trees keep their own structure.
        content_controls: list[ft.Control] = [topbar]
        banner = self.build_warning_banner()
        if banner is not None:
            content_controls.append(banner)

        page_body: ft.Control = ft.Container(
            data="shell_page_content",
            content=page_content,
            padding=26,
            expand=True,
        )
        # Silent expiry mode (profile-configured): allow navigation, but block
        # content interactions (buttons/searches) without showing any message.
        if build_profile.actions_disabled_now():
            page_body = ft.Stack(
                controls=[
                    page_body,
                    ft.Container(expand=True, bgcolor="#00000000", on_click=lambda _e: None),
                ],
                expand=True,
            )

        content_controls.append(page_body)
        content = ft.Column(
            controls=content_controls,
            spacing=0,
            expand=True,
        )

        layout = ft.Row(
            controls=[
                self.build_sidebar(),
                ft.Container(
                    content=content,
                    expand=True,
                ),
            ],
            spacing=0,
            expand=True,
            vertical_alignment=ft.CrossAxisAlignment.STRETCH,
        )

        self.page.controls.clear()
        self.page.add(layout)
        self.page.update()
