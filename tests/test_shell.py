"""The shell (ADR-014): three tabs with a pill on the current one, the bell with its count,
the four agents as animals, and the simple Notifications list."""

import pytest

from wattsitter.web import icons
from wattsitter.web.deps import pages

TABS = [("/timeline", "Timeline"), ("/insights", "Insights"), ("/setup", "Devices"),
        ("/activity", "Logs"), ("/settings", "Settings")]  # fmt: skip


@pytest.mark.parametrize(
    ("path", "here"),
    [("/timeline", "/timeline"), ("/setup", "/setup"), ("/devices/Plug-1", "/setup"),
     ("/patterns", "/insights"), ("/plan", "/insights"), ("/insights", "/insights"),
     ("/activity", "/activity"), ("/settings", "/settings")],
)  # fmt: skip
def test_five_tabs_in_order_on_every_page_with_the_current_one_marked(client, path, here):
    c, _, _ = client
    page = " ".join(c.get(path).text.split())
    bar = page[page.index('<nav class="tabbar"') :]
    bar = bar[: bar.index("</nav>")]
    links = bar.split('<a class="tab" href="')[1:]
    assert [x.split('"')[0] for x in links] == [href for href, _ in TABS]  # in this order
    for link, (_, label) in zip(links, TABS, strict=True):  # its pill (the icon), its word
        assert '<span class="pill">' in link and link.split("</a>")[0].endswith(label)
    assert 'class="badge"' not in bar and 'class="fab"' not in bar
    side = page[page.index('<nav class="side"') :]
    side = side[: side.index("</nav>")]
    assert side.count('class="nav"') == 3  # Logs and Settings sit at its foot
    assert 'class="top-ic logs"' not in page and 'class="top-ic gear"' not in page
    for nav in (bar, side):  # the current place is marked once in each
        assert nav.count('aria-current="page"') == 1
        assert nav.count(f'href="{here}" aria-current="page"') == 1


def test_the_bell_counts_the_unread_notices(client):
    c, _, _ = client
    page = " ".join(c.get("/settings").text.split())  # on every page, not only Insights
    bell = 'bell" id="bell" href="/notifications" aria-label="Notifications, 2 unread"'
    assert bell in page
    assert '<span class="count num">2</span>' in page  # 1 question + 1 note
    c.get("/notifications")  # opening the list reads nothing (S6b)
    assert 'aria-label="Notifications, 2 unread"' in c.get("/insights").text


def test_with_nothing_unread_the_bell_has_no_count(client):
    c, db, _ = client
    db.execute("UPDATE notices SET read = at")
    db.commit()
    page = c.get("/insights").text
    assert 'aria-label="Notifications"' in page and 'class="count' not in page


def test_the_notifications_page_lists_what_waits_and_the_notes(client):
    c, _, _ = client
    page = " ".join(c.get("/notifications").text.split())
    assert "<title>Notifications · Wattsitter</title>" in page
    assert "Desk 2 is still on. Switch it off?" in page and "Desk 1 ran &lt;late&gt;." in page
    assert 'class="top-ic bell" id="bell" href="/notifications" aria-current="page"' in page
    assert 'aria-label="Notifications, 2 unread"' in page  # nothing is read by opening it
    assert 'class="tab" href="/" aria-current' not in page  # no tab is current here


AGENTS = [("housemate", "Housemate", "#0d3b2e"), ("planner", "Planner", "#c8f169"),
          ("assistant", "Wattsitter", "#0d3b2e"), ("hub", "Hub", "#e3e1d8")]  # fmt: skip


@pytest.mark.parametrize(("name", "label", "ground"), AGENTS)
def test_each_agent_is_its_animal_with_a_text_label(name, label, ground):
    macro = pages.env.get_template("_agent.html").module.agent  # type: ignore[attr-defined]
    for size in (15, 22, 32, 40, 48):
        svg = str(macro(name, size))
        assert svg.startswith(f'<svg class="agent" width="{size}" height="{size}"')
        assert f'role="img" aria-label="{label}"' in svg and f'fill="{ground}"' in svg


def test_the_four_animals_are_drawn_differently():
    macro = pages.env.get_template("_agent.html").module.agent  # type: ignore[attr-defined]
    drawings = {str(macro(n, 22)).split(">", 1)[1] for n, _, _ in AGENTS}
    assert len(drawings) == 4


def test_wattsitter_wears_the_apps_logo():
    """The front agent is the app: it wears the logo's house and gauge, not an animal."""
    macro = pages.env.get_template("_agent.html").module.agent  # type: ignore[attr-defined]
    svg = str(macro("assistant", 22))
    assert 'aria-label="Wattsitter"' in svg and 'd="M12 28L32 12l20 16"' in svg


def test_on_the_timeline_the_bell_ends_the_filter_row(client):
    c, _, _ = client
    page = " ".join(c.get("/timeline").text.split())
    row = page[page.index('<nav class="tl-filters icon-row"') :]
    row = row[: row.index("</nav>")]
    assert 'id="bell"' in row and page.count('id="bell"') == 1
    assert '<h1 class="tl-title phone-sr">Timeline</h1>' in page  # the tab names it on a phone
    assert '<span class="lbl">Housemate</span>' in row  # a phone shows the chosen one's name


IN_TABS = [("/insights", "Overview", "home"), ("/patterns", "Patterns", "trend"),
           ("/plan", "This week&#39;s plan", "plan")]  # fmt: skip


@pytest.mark.parametrize(("path", "here"), [(h, label) for h, label, _ in IN_TABS])
def test_insights_has_three_tabs_with_icons_and_the_bell_at_the_end(client, path, here):
    c, _, _ = client
    page = " ".join(c.get(path).text.split())
    row = page[page.index('<nav class="in-tabs icon-row"') :]
    row = row[: row.index("</nav>")]
    tabs = row.split('<a href="')[1:]
    assert [x.split('"')[0] for x in tabs] == [h for h, _, _ in IN_TABS]
    for tab, (_, label, name) in zip(tabs, IN_TABS, strict=True):  # an icon, then the name
        assert icons.PATHS[name] in tab and tab.split("</a>")[0].endswith(
            f'<span class="lbl">{label}</span>')  # fmt: skip
    assert f'aria-current="page" title="{here}">' in row and row.count("aria-current") == 1
    assert 'id="bell"' in row and page.count('id="bell"') == 1
