#!/usr/bin/python
"""Independent GNOME-style application grid for Caelestia."""
import json
import hashlib
import re
import os
from pathlib import Path
import sys
import time
import tempfile
from copy import deepcopy
import fcntl
from ctypes import CDLL, RTLD_GLOBAL

def double_tap():
    """Record the release before loading GTK so startup time cannot skew the interval."""
    runtime = os.environ.get('XDG_RUNTIME_DIR')
    if not runtime:
        sys.exit('XDG_RUNTIME_DIR is unset. Start the launcher inside Hyprland.')
    path = Path(runtime) / f'caelestia-grid-tap-{os.getuid()}'
    with path.open('a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        try:
            previous = float(stream.read())
        except ValueError:
            previous = 0
        now = time.monotonic()
        double = previous > 0 and 0 < now - previous <= 0.4
        stream.seek(0)
        stream.truncate()
        stream.write('0' if double else str(now))
        return double


if __name__ == '__main__' and '--tap' in sys.argv and not double_tap():
    sys.exit(0)

# Request English GTK strings and desktop entries only for this process.
USER_LANGUAGE = os.environ.get('LANGUAGE')
if __name__ == '__main__':
    os.environ['LANGUAGE'] = 'en'

# Load before GTK/libwayland, as required by gtk4-layer-shell.
os.environ['GDK_BACKEND'] = 'wayland'
CDLL('libgtk4-layer-shell.so.0', mode=RTLD_GLOBAL)
import gi
gi.require_foreign('cairo')
gi.require_version('PangoCairo', '1.0')
gi.require_version('Gtk', '4.0')
gi.require_version('Gtk4LayerShell', '1.0')
from gi.repository import Gtk, Gdk, Gio, GLib, Pango, PangoCairo, Gtk4LayerShell as LayerShell

BASE = Path(__file__).resolve().parent
CODE_VERSION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
# GTK layout properties are not all exposed as native CSS properties.
# Read our literal size variables from the same CSS file as the theme.
SIZE_DEFAULTS = {
    'search_text_offset_y': 1, 'window_width': 1000, 'window_height': 680, 'root_spacing': 16,
    'outer_margin': 24, 'toolbar_spacing': 10, 'grid_spacing': 12,
    'grid_row_spacing': 36, 'grid_columns': 4, 'tile_spacing': 10,
    'app_icon_size': 64, 'icon_container_size': 64,
    'preview_spacing': 4, 'preview_icon_size': 22,
    'label_width_chars': 20, 'label_lines': 2, 'label_height': 40, 'label_offset_y': 1,
    'tile_width': 128, 'tile_height': 124,
    'context_spacing': 4, 'context_min_width': 240, 'dialog_width': 360,
    'dialog_spacing': 12, 'dialog_margin': 20,
}
UNITLESS_SIZES = {'grid_columns', 'label_width_chars', 'label_lines'}

def read_sizes(path=BASE / 'src/styles/variables.css'):
    css = re.sub(r'/\*.*?\*/', '', path.read_text(), flags=re.S)
    declarations = dict(re.findall(r'(--[a-z][a-z0-9-]*)\s*:\s*([^;{}]+)\s*;', css))
    sizes = {}
    for key, fallback in SIZE_DEFAULTS.items():
        name = '--' + key.replace('_', '-')
        raw = declarations.get(name, str(fallback) + ('' if key in UNITLESS_SIZES else 'px')).strip()
        pattern = r'(\d+)' if key in UNITLESS_SIZES else r'(\d+)px'
        match = re.fullmatch(pattern, raw)
        minimum = 0 if 'spacing' in key or 'margin' in key or 'offset' in key else 1
        if not match or int(match[1]) < minimum:
            unit = '' if key in UNITLESS_SIZES else ' followed by px'
            raise ValueError(f'{name} requires an integer{unit}, got {raw!r}')
        sizes[key] = int(match[1])
    return sizes

def panel_geometry(width, height, sizes):
    """Use logical pixels; GDK has already applied the monitor scale."""
    panel_width = max(1, min(sizes['window_width'], width - 32))
    panel_height = max(1, min(sizes['window_height'], height - 32))
    available = max(1, panel_width - sizes['outer_margin'] * 2 - 20)
    columns = max(1, min(sizes['grid_columns'],
                        (available + sizes['grid_spacing']) //
                        (sizes['tile_width'] + sizes['grid_spacing'])))
    return panel_width, panel_height, columns


def search_key(text):
    return ' '.join(text.casefold().split())


def compact_name(text):
    return re.sub(r'[\s._-]+', '', text)


def search_rank(name, query, compact, words):
    if name == query or (compact and compact_name(name) == compact):
        return 0
    if name.startswith(query) or (compact and compact_name(name).startswith(compact)):
        return 1
    if query in name.split():
        return 2
    if query in name or (compact and compact in compact_name(name)):
        return 3
    if len(words) > 1 and all(word in name for word in words):
        return 4
    return None


def matching_apps(apps, layout, query='', folder=None, favorites=False):
    """Rank visible names ahead of desktop IDs and description-only matches."""
    query = search_key(query)
    if query:
        compact = compact_name(query)
        words = query.split()
        matches = []
        for aid, app in apps.items():
            name = search_key(app.get_display_name())
            rank = search_rank(name, query, compact, words)
            if rank is None:
                if search_rank(aid.casefold().removesuffix('.desktop'), query, compact, words) is not None:
                    rank = 5
                elif query in search_key(app.get_description() or ''):
                    rank = 6
                else:
                    continue
            matches.append((rank, name, aid))
        return [aid for _, _, aid in sorted(matches)]

    grouped = {i for ids in layout['folders'].values() for i in ids}
    result = []
    for aid, app in sorted(apps.items(), key=lambda item: item[1].get_display_name().casefold()):
        if folder is not None:
            if aid not in layout['folders'].get(folder, []):
                continue
        elif favorites:
            if aid not in layout['favorites']:
                continue
        elif aid in grouped:
            continue
        result.append(aid)
    return result


LANGUAGES = json.loads((BASE / 'src/languages.json').read_text(encoding='utf-8'))
STYLE = read_sizes()
STATE = Path.home() / '.local/share/caelestia-app-grid/layout.json'

class Layout:
    def __init__(self, path=STATE):
        self.path = path
        self.data = {'folders': {}, 'favorites': []}
        self.damaged = None
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError('Expected a JSON object')
            folders = data.get('folders', {})
            favorites = data.get('favorites', [])
            if not isinstance(folders, dict) or not isinstance(data.get('language', 'en'), str):
                raise ValueError('Invalid folder list or language')
            for ids in [favorites, *folders.values()]:
                if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                    raise ValueError('Invalid app ID list')
            self.data.update(data)
        except ValueError as error:
            self.damaged = raw
            print(f'Invalid layout in {path}: {error}. Using defaults.', file=sys.stderr)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.damaged is not None:
            # Keep the original untouched until the first intentional edit.
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix='layout.invalid-',
                                             suffix='.json', delete=False) as backup:
                backup.write(self.damaged)
                backup.flush()
                os.fsync(backup.fileno())
            self.damaged = None
            print(f'Saved original layout to {backup.name}', file=sys.stderr)
        tmp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                          prefix='.layout-', delete=False)
        try:
            with tmp:
                json.dump(self.data, tmp, ensure_ascii=False, indent=2)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, self.path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def move(self, app_id, folder=None, *, save=True):
        for apps in self.data['folders'].values():
            if app_id in apps:
                apps.remove(app_id)
        if folder is not None:
            self.data['folders'][folder].append(app_id)
        if save:
            self.save()

def paint_caption(cr, layout, width, height):
    """Center the actual glyphs, retaining a clear edge on all four sides."""
    layout.set_alignment(Pango.Alignment.CENTER)
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_ellipsize(Pango.EllipsizeMode.END)
    char_width = layout.get_context().get_metrics(layout.get_font_description(), None).get_approximate_char_width()
    layout.set_width(min(max(1, width - 6) * Pango.SCALE, STYLE['label_width_chars'] * char_width))
    for lines in range(STYLE['label_lines'], 0, -1):
        layout.set_height(-lines)
        ink, logical = layout.get_pixel_extents()
        if ink.height <= height - 4:
            break
    paint_centered(cr, layout, width, height, STYLE['label_offset_y'])


def paint_centered(cr, layout, width, height, offset):
    ink, logical = layout.get_pixel_extents()
    x = round((width - logical.width) / 2) - logical.x
    y = round((height - ink.height) / 2) - ink.y + offset
    y = max(1 - ink.y, min(y, height - ink.height - ink.y - 1))
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)


def draw_caption(area, cr, width, height, name):
    color = area.get_color()
    cr.set_source_rgba(color.red, color.green, color.blue, color.alpha)
    paint_caption(cr, area.create_pango_layout(name), width, height)


def draw_action(area, cr, width, height, text):
    color = area.get_color()
    cr.set_source_rgba(color.red, color.green, color.blue, color.alpha)
    paint_centered(cr, area.create_pango_layout(text), width, height, 1)


def paint_search(cr, layout, height, offset, scroll=0):
    # Use one baseline while typing, including letters with accents and descenders.
    ink, logical = layout.get_pixel_extents()
    y = round((height - logical.height) / 2) - logical.y + offset
    y = max(1 - ink.y, min(y, height - ink.height - ink.y - 1))
    cr.move_to(-scroll, y)
    PangoCairo.show_layout(cr, layout)


class SearchField(Gtk.Overlay):
    """GTK handles editing and caret blinking. Cairo paints the visible glyphs."""
    def __init__(self):
        super().__init__(hexpand=True)
        self.editor = Gtk.Text(hexpand=True, margin_top=2 * STYLE['search_text_offset_y'])
        self.prompt = ''
        self.set_child(self.editor)
        self.ink = Gtk.DrawingArea(can_target=False)
        self.ink.add_css_class('search-ink')
        self.ink.set_draw_func(self.draw_text)
        self.add_overlay(self.ink)
        self.composing = False
        self.editor.connect('preedit-changed', self.preedit_changed)
        for prop in ('text', 'cursor-position', 'selection-bound', 'scroll-offset'):
            self.editor.connect('notify::' + prop, self.refresh)
        self.refresh()

    def preedit_changed(self, editor, preedit):
        self.composing = bool(preedit)
        self.refresh()

    def refresh(self, *_):
        text = self.editor.get_text()
        # Preserve GTK's own shaping and highlights for IME, RTL and selections.
        native = (self.composing or bool(self.editor.get_selection_bounds())
                  or Pango.find_base_dir(text, -1) == Pango.Direction.RTL
                  or self.editor.get_direction() == Gtk.TextDirection.RTL)
        if native:
            self.editor.remove_css_class('custom-ink')
        else:
            self.editor.add_css_class('custom-ink')
        self.ink.set_visible(not native)
        if text:
            self.ink.remove_css_class('hint')
        else:
            self.ink.add_css_class('hint')
        self.ink.queue_draw()

    def draw_text(self, area, cr, width, height):
        text = self.editor.get_text()
        layout = self.editor.create_pango_layout(text or self.prompt)
        layout.set_single_paragraph_mode(True)
        if not text:
            layout.set_width(width * Pango.SCALE)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
        color = area.get_color()
        cr.set_source_rgba(color.red, color.green, color.blue, color.alpha)
        paint_search(cr, layout, height, STYLE['search_text_offset_y'],
                     self.editor.props.scroll_offset if text else 0)


class Menu:
    def __init__(self):
        self.layout = Layout()
        self.saved_layout = deepcopy(self.layout.data)
        self.language = self.layout.data.get('language', 'en')
        if self.language not in LANGUAGES:
            self.language = 'en'
        self.tr = LANGUAGES[self.language]
        self.folder = None
        self.only_favorites = False
        self.win = None
        self.tiles = []
        self.view_signature = None
        self.columns = STYLE['grid_columns']
        self.geometry = None
    def do_activate(self):
        if self.win and self.win.get_visible():
            self.win.set_visible(False)
            return
        global STYLE
        try:
            sizes = read_sizes()
        except (OSError, ValueError) as error:
            print(f'Invalid CSS size ({error}). Keeping previous settings.', file=sys.stderr)
            sizes = STYLE
        if self.win and sizes != STYLE:
            Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.css)
            self.win.destroy()
            self.win = None
        STYLE = sizes
        if not self.win:
            self.build()
        self.css.load_from_path(str(BASE / 'src/styles/style.css'))
        self.apps = {a.get_id(): a for a in Gio.AppInfo.get_all() if a.should_show() and a.get_id()}
        self.folder = None
        self.only_favorites = False
        self.search.set_text('')
        self.render()
        self.win.set_focus(self.search)
        self.win.present()
        print(f"APP_GRID_READY version={CODE_VERSION} pid={os.getpid()} file={Path(__file__).resolve()}", flush=True)

    def button(self, text, callback):
        b = Gtk.Button(label=text)
        label = b.get_child()
        if isinstance(label, Gtk.Label):
            label.set_xalign(0.5)
            label.set_yalign(0.5)
            label.set_justify(Gtk.Justification.CENTER)
            label.set_max_width_chars(34)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            b.set_tooltip_text(text)
        b.connect('clicked', lambda *_: callback())
        return b
    def action_button(self, text, icon, callback, style='tonal'):
        button = self.button('', callback)
        button.add_css_class(style)
        content = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        image = Gtk.Image.new_from_icon_name(icon)
        image.set_valign(Gtk.Align.CENTER)
        image.set_pixel_size(16)
        content.append(image)
        if text:
            # Keep GTK's natural text measurement, but center the visible ink.
            action_label = Gtk.Overlay()
            measure = Gtk.Label(label=text, margin_start=2, margin_end=2)
            measure.set_opacity(0)
            action_label.set_child(measure)
            drawing = Gtk.DrawingArea()
            drawing.set_can_target(False)
            drawing.set_draw_func(draw_action, text)
            action_label.add_overlay(drawing)
            content.append(action_label)
            button.set_tooltip_text(text)
            button.update_property([Gtk.AccessibleProperty.LABEL], [text])
        button.set_child(content)
        return button

    def choose_language(self):
        pop = Gtk.Popover(autohide=True)
        pop.set_parent(self.language_button)
        pop.connect('closed', lambda p: p.unparent())
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    min_content_width=220, max_content_height=360,
                                    propagate_natural_height=True, propagate_natural_width=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=STYLE['context_spacing'])
        scroll.set_child(box)
        pop.set_child(scroll)

        def choose(code):
            pop.popdown()
            GLib.idle_add(self.set_language, code)

        for code, strings in LANGUAGES.items():
            prefix = '✓  ' if code == self.language else ''
            option = self.button(prefix + strings['name'], lambda c=code: choose(c))
            option.get_child().set_xalign(0)
            box.append(option)
        pop.popup()

    def save_layout(self, error_label=None):
        try:
            self.layout.save()
        except OSError as exc:
            self.layout.data = deepcopy(self.saved_layout)
            target = self.status if error_label is None else error_label
            target.set_text(str(exc))
            return False
        self.saved_layout = deepcopy(self.layout.data)
        return True

    def set_language(self, code):
        if code != self.language:
            self.layout.data['language'] = code
            if not self.save_layout():
                return False
            self.language = code
            self.tr = LANGUAGES[code]
            self.refresh_language()
            self.render()
        self.search.grab_focus_without_selecting()
        return False

    def refresh_language(self):
        self.field.prompt = self.tr['search'] + '…'
        self.search.update_property([Gtk.AccessibleProperty.LABEL], [self.tr['search']])
        self.field.ink.queue_draw()
        self.clear_search.set_tooltip_text(self.tr['clear'])
        self.clear_search.update_property([Gtk.AccessibleProperty.LABEL], [self.tr['clear']])
        bar = self.toolbar
        while bar.get_first_child():
            bar.remove(bar.get_first_child())
        self.back = self.action_button('', 'go-previous-symbolic', self.go_back)
        self.back.set_tooltip_text(self.tr['all'])
        self.back.update_property([Gtk.AccessibleProperty.LABEL], [self.tr['all']])
        bar.append(self.back)
        self.title = Gtk.Label(label=self.tr['apps'], hexpand=True, xalign=0,
                               ellipsize=Pango.EllipsizeMode.END, width_chars=1)
        self.title.add_css_class('heading')
        bar.append(self.title)
        self.language_button = self.action_button(self.language.upper(), 'preferences-desktop-locale-symbolic',
                                                  self.choose_language)
        title = self.tr['language'] + ' · ' + self.tr['name']
        self.language_button.set_tooltip_text(title)
        self.language_button.update_property([Gtk.AccessibleProperty.LABEL], [title])
        bar.append(self.language_button)
        self.favorite_button = self.action_button(self.tr['favorites'], 'starred-symbolic', self.favorites)
        bar.append(self.favorite_button)
        self.folder_button = self.action_button(self.tr['new'], 'folder-new-symbolic', lambda: self.name_dialog(), 'accent')
        bar.append(self.folder_button)
        close = self.action_button('', 'window-close-symbolic', lambda: self.win.set_visible(False), 'close-button')
        close.set_tooltip_text(self.tr['close'])
        close.update_property([Gtk.AccessibleProperty.LABEL], [self.tr['close']])
        bar.append(close)
        if self.geometry:
            self.fit_toolbar(self.geometry[0])

    def build(self):
        if not LayerShell.is_supported():
            raise RuntimeError('The launcher requires Wayland with layer-shell support (Hyprland).')
        self.win = Gtk.Window(title='Apps• Caelestia')
        LayerShell.init_for_window(self.win)
        if not LayerShell.is_layer_window(self.win):
            self.win.destroy()
            self.win = None
            raise RuntimeError('Could not create a layer-shell widget. The launcher will not open as a regular window.')
        LayerShell.set_namespace(self.win, 'caelestia-app-grid')
        LayerShell.set_layer(self.win, LayerShell.Layer.OVERLAY)
        LayerShell.set_keyboard_mode(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        LayerShell.set_exclusive_zone(self.win, -1)
        for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
            LayerShell.set_anchor(self.win, edge, True)
        self.win.set_hide_on_close(True)
        self.win.set_decorated(False)
        self.win.add_css_class('app-grid')
        self.css = Gtk.CssProvider()
        self.css.load_from_path(str(BASE / 'src/styles/style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.geometry = None
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=STYLE['root_spacing'])
        for name in ('top', 'bottom', 'start', 'end'):
            getattr(root, 'set_margin_' + name)(STYLE['outer_margin'])
        overlay = Gtk.Overlay()
        self.win.set_child(overlay)
        backdrop = Gtk.DrawingArea(hexpand=True, vexpand=True)
        backdrop.connect('resize', self.resize_panel)
        backdrop.add_css_class('menu-backdrop')
        overlay.set_child(backdrop)
        outside = Gtk.GestureClick()
        outside.connect('released', lambda *_: self.win.set_visible(False))
        backdrop.add_controller(outside)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.panel = panel
        panel.set_focusable(True)
        panel.add_css_class('menu-panel')
        panel.set_size_request(STYLE['window_width'], STYLE['window_height'])
        panel.append(root)
        root.set_vexpand(True)
        overlay.add_overlay(panel)
        self.toolbar = Gtk.Box(spacing=STYLE['toolbar_spacing'])
        root.append(self.toolbar)
        self.search_bar = Gtk.Box(spacing=10)
        self.search_bar.add_css_class('search-bar')
        self.search_icon = Gtk.Image.new_from_icon_name('system-search-symbolic')
        self.search_icon.set_valign(Gtk.Align.CENTER)
        self.search_icon.set_pixel_size(16)
        self.search_bar.append(self.search_icon)
        self.field = field = SearchField()
        self.search = field.editor
        self.search_bar.append(field)
        self.clear_search = Gtk.Button(icon_name='edit-clear-symbolic', valign=Gtk.Align.CENTER)
        self.clear_search.add_css_class('search-clear')
        self.refresh_language()
        self.clear_search.connect('clicked', self.clear_query)
        self.search_bar.append(self.clear_search)
        self.search.connect('changed', self.search_changed)
        self.search.connect('activate', self.first_result)
        # Observe presses before Gtk.Text handles caret placement or selection.
        click = Gtk.GestureClick(button=0)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect('pressed', self.on_window_press)
        self.win.add_controller(click)
        root.append(self.search_bar)
        self.scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                          vscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_overlay_scrolling(False)
        self.content_stack = Gtk.Stack(vexpand=True)
        self.content_stack.add_named(self.scroller, 'apps')
        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                             halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        empty_icon = Gtk.Image.new_from_icon_name('system-search-symbolic')
        empty_icon.set_pixel_size(32)
        empty_icon.add_css_class('muted')
        self.empty.append(empty_icon)
        self.empty_title = Gtk.Label()
        self.empty_title.add_css_class('empty-title')
        self.empty.append(self.empty_title)
        self.empty_detail = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=36)
        self.empty_detail.add_css_class('caption')
        self.empty.append(self.empty_detail)
        self.content_stack.add_named(self.empty, 'empty')
        root.append(self.content_stack)
        self.grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.SINGLE, homogeneous=True,
                                column_spacing=STYLE['grid_spacing'], row_spacing=STYLE['grid_row_spacing'], max_children_per_line=STYLE['grid_columns'], min_children_per_line=1,
                                valign=Gtk.Align.START)
        self.grid.set_margin_top(4)
        self.grid.set_margin_bottom(8)
        self.grid.set_margin_start(4)
        self.grid.set_margin_end(4)
        self.scroller.set_child(self.grid)
        viewport = self.scroller.get_child()
        if isinstance(viewport, Gtk.Viewport):
            viewport.set_scroll_to_focus(True)
        self.status = Gtk.Label(wrap=True)
        self.status.set_halign(Gtk.Align.CENTER)
        self.status.add_css_class('caption')
        root.append(self.status)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.win.add_controller(keys)
    def resize_panel(self, area, width, height):
        if width <= 0 or height <= 0:
            return
        geometry = panel_geometry(width, height, STYLE)
        if geometry == self.geometry:
            return
        self.geometry = geometry
        panel_width, panel_height, self.columns = geometry
        self.panel.set_size_request(panel_width, panel_height)
        self.grid.set_min_children_per_line(1)
        self.grid.set_max_children_per_line(self.columns)
        self.grid.set_min_children_per_line(self.columns)
        self.fit_toolbar(panel_width)

    def fit_toolbar(self, panel_width):
        compact = panel_width < 760
        for button in (self.favorite_button, self.folder_button):
            label = button.get_child().get_last_child()
            label.set_visible(not compact)
            button.get_child().set_spacing(0 if compact else 8)

    def search_focused(self):
        focus = self.win.get_focus()
        return focus == self.search or (focus is not None and focus.is_ancestor(self.search))

    def on_window_press(self, gesture, count, x, y):
        if self.focus_in_popup():
            return
        target = self.win.pick(x, y, Gtk.PickFlags.DEFAULT)
        if target == self.search_bar or (target and target.is_ancestor(self.search_bar)):
            if gesture.get_current_button() == Gdk.BUTTON_PRIMARY:
                self.search.grab_focus()
        elif self.search_focused():
            # Leave the event unclaimed so the clicked widget can handle it.
            self.panel.grab_focus()

    def focus_in_popup(self):
        widget = self.win.get_focus()
        while widget:
            if isinstance(widget, Gtk.Popover):
                return True
            widget = widget.get_parent()
        return False

    def select_tile(self, index):
        tile = self.tiles[index]
        self.grid.select_child(tile.get_parent())
        tile.grab_focus()

    def move_selection(self, focus, key):
        if not self.tiles:
            return
        if focus not in self.tiles:
            self.select_tile(0)
            return
        index = self.tiles.index(focus)
        row, column = divmod(index, self.columns)
        if key == Gdk.KEY_Up and row == 0:
            self.grid.unselect_all()
            self.search.grab_focus()
            return
        if key == Gdk.KEY_Left and column == 0:
            return
        if key == Gdk.KEY_Right and column == self.columns - 1:
            return
        if key == Gdk.KEY_Down:
            if (row + 1) * self.columns >= len(self.tiles):
                return
            target = min(index + self.columns, len(self.tiles) - 1)
        else:
            target = index + {Gdk.KEY_Left: -1, Gdk.KEY_Right: 1,
                              Gdk.KEY_Up: -self.columns}[key]
        if 0 <= target < len(self.tiles):
            self.select_tile(target)

    def key(self, controller, key, code, state):
        focus = self.win.get_focus()
        if self.focus_in_popup():
            return False
        if key == Gdk.KEY_Escape:
            if self.search.get_text():
                self.clear_query()
            elif self.folder or self.only_favorites:
                self.go_back()
            else:
                self.win.set_visible(False)
            return True
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK |
                    Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.META_MASK):
            return False
        char = chr(Gdk.keyval_to_unicode(key))
        if char.isprintable() and not char.isspace() and not self.search_focused():
            # Forward the original event once so GTK handles the active layout.
            if self.search.grab_focus_without_selecting():
                self.grid.unselect_all()
                self.search.set_position(-1)
                return controller.forward(self.search)
        if state & Gdk.ModifierType.SHIFT_MASK and key != Gdk.KEY_F10:
            return False
        arrows = (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down)
        if key in arrows:
            # Consume arrows before the scroller or text editor handles them.
            self.move_selection(focus, key)
            return True
        if focus in self.tiles:
            if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                focus.emit('clicked')
                return True
            if key == Gdk.KEY_Menu or (key == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK):
                self.context(focus, focus.app_id, focus.folder_name)
                return True
        return False
    def go_back(self):
        self.folder = None
        self.only_favorites = False
        self.search.set_text('')
        self.render()
        self.search.grab_focus()
    def favorites(self):
        self.folder = None
        self.only_favorites = not self.only_favorites
        self.search.set_text('')
        self.render()
        self.search.grab_focus()
    def render(self):
        if not self.win: return
        child = self.grid.get_first_child()
        while child:
            following = child.get_next_sibling()
            self.grid.remove(child)
            child = following
        # Rebuild the focus order together with the visible tiles.
        self.tiles = []
        q = self.search.get_text().casefold().strip()
        signature = (q, self.folder, self.only_favorites)
        if signature != self.view_signature:
            self.scroller.get_vadjustment().set_value(0)
        self.view_signature = signature
        self.clear_search.set_visible(bool(self.search.get_text()))
        self.title.set_text(self.folder or (self.tr['favorites'] if self.only_favorites else self.tr['apps']))
        self.back.set_visible(bool(self.folder or self.only_favorites))
        if self.only_favorites:
            self.favorite_button.add_css_class('selected')
        else:
            self.favorite_button.remove_css_class('selected')
        folders = self.layout.data['folders']
        if not q and not self.folder and not self.only_favorites:
            for name in folders:
                self.append_tile(self.tile(name, folder=name))
        visible = matching_apps(self.apps, self.layout.data, q, self.folder, self.only_favorites)
        for aid in visible:
            self.append_tile(self.tile(self.apps[aid].get_display_name(), aid=aid))
        self.results = visible
        has_content = bool(self.tiles)
        self.content_stack.set_visible_child_name('apps' if has_content else 'empty')
        self.empty_title.set_text(self.tr['none'] if q else self.tr['empty'])
        self.empty_detail.set_text(self.tr['try'] if q else
                                  (self.tr['fav_hint'] if self.only_favorites else
                                   self.tr['folder_hint']))
        status = f"{self.tr['apps']}: {len(visible)}"
        if not q and not self.folder and not self.only_favorites:
            status += f"  ·  {self.tr['folders']}: {len(folders)}"
        self.status.set_text(status)
    def append_tile(self, tile):
        self.grid.append(tile)
        # Only the real button is a tab stop, not its FlowBox wrapper as well.
        self.grid.get_last_child().set_focusable(False)

    def tile(self, name, aid=None, folder=None):
        # Keep the hit area centered instead of filling the FlowBox column.
        b = Gtk.Button(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, hexpand=False)
        b.app_id, b.folder_name = aid, folder
        self.tiles.append(b)
        b.update_property([Gtk.AccessibleProperty.LABEL], [name])
        b.set_tooltip_text(name)
        b.add_css_class('tile')
        if folder:
            b.add_css_class('folder-tile')
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=STYLE['tile_spacing'],
                      valign=Gtk.Align.CENTER)
        b.set_child(box)
        icon_slot = Gtk.CenterBox(orientation=Gtk.Orientation.VERTICAL)
        icon_slot.set_size_request(STYLE['icon_container_size'], STYLE['icon_container_size'])
        icon_slot.set_halign(Gtk.Align.CENTER)
        icon_frame = Gtk.Overlay()
        icon_frame.set_halign(Gtk.Align.CENTER)
        icon_frame.set_child(icon_slot)
        if aid in self.layout.data['favorites']:
            badge = Gtk.Image.new_from_icon_name('starred-symbolic')
            badge.set_pixel_size(12)
            badge.set_halign(Gtk.Align.END)
            badge.set_valign(Gtk.Align.START)
            badge.set_can_target(False)
            badge.add_css_class('favorite-badge')
            icon_frame.add_overlay(badge)
            b.update_property([Gtk.AccessibleProperty.DESCRIPTION], [self.tr['favorites']])
        box.append(icon_frame)
        if aid:
            img = Gtk.Image.new_from_gicon(self.apps[aid].get_icon() or Gio.ThemedIcon.new('application-x-executable'))
            img.set_pixel_size(STYLE['app_icon_size'])
            img.set_halign(Gtk.Align.CENTER)
            icon_slot.set_center_widget(img)
        else:
            icon_slot.add_css_class('folder-container')
            members = [i for i in self.layout.data['folders'][folder] if i in self.apps]
            preview = Gtk.Grid(column_spacing=STYLE['preview_spacing'], row_spacing=STYLE['preview_spacing'], halign=Gtk.Align.CENTER,
                               column_homogeneous=True, row_homogeneous=True)
            preview.add_css_class('folder-preview')
            for index in range(4):
                if index == 3 and len(members) > 4:
                    item = Gtk.Label(label='+' + str(len(members) - 3))
                    item.add_css_class('folder-count')
                elif index < len(members):
                    item = Gtk.Image.new_from_gicon(self.apps[members[index]].get_icon() or Gio.ThemedIcon.new('application-x-executable'))
                    item.set_pixel_size(STYLE['preview_icon_size'])
                else:
                    item = Gtk.Box()
                item.set_size_request(STYLE['preview_icon_size'], STYLE['preview_icon_size'])
                preview.attach(item, index % 2, index // 2, 1, 1)
            icon_slot.set_center_widget(preview)
            names = [self.apps[i].get_display_name() for i in members]
            summary = '\n'.join(names[:6]) or self.tr['empty_folder']
            if len(names) > 6:
                summary += f'\n+{len(names) - 6}'
            b.set_tooltip_text(summary)
            b.update_property([Gtk.AccessibleProperty.DESCRIPTION], [', '.join(names)])
        if aid in self.layout.data['favorites']:
            b.add_css_class('favorite-tile')
        label = Gtk.DrawingArea(content_height=STYLE['label_height'], hexpand=True)
        label.set_can_target(False)
        label.add_css_class('app-label')
        label.set_draw_func(draw_caption, name)
        box.append(label)
        b.set_size_request(STYLE['tile_width'], STYLE['tile_height'])
        b.connect('clicked', lambda *_: self.launch(aid) if aid else self.open_folder(folder))
        right = Gtk.GestureClick(button=3)
        right.connect('pressed', lambda *_: self.context(b, aid, folder))
        b.add_controller(right)
        if aid:
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.connect('prepare', lambda *_: Gdk.ContentProvider.new_for_value(aid))
            b.add_controller(drag)
        drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        drop.connect('drop', lambda target, value, x, y: self.drop(value, aid, folder))
        b.add_controller(drop)
        return b
    def drop(self, source, target, folder):
        if source not in self.apps or source == target: return False
        if folder:
            return self.move(source, folder)
        else:
            self.name_dialog(ids=[source, target])
        return True
    def open_folder(self, folder):
        self.folder = folder
        self.only_favorites = False
        self.render()
        self.search.grab_focus()
    def launch(self, aid, action=None):
        try:
            context = Gdk.Display.get_default().get_app_launch_context()
            if USER_LANGUAGE is None:
                context.unsetenv('LANGUAGE')
            else:
                context.setenv('LANGUAGE', USER_LANGUAGE)
            if action: self.apps[aid].launch_action(action, context)
            else: self.apps[aid].launch([], context)
            self.win.set_visible(False)
        except GLib.Error as error:
            self.status.set_text(str(error))
    def clear_query(self, *_):
        self.search.set_text('')
        self.search.grab_focus()

    def search_changed(self, *_):
        self.clear_search.set_visible(bool(self.search.get_text()))
        query = self.search.get_text().casefold().strip()
        if self.view_signature != (query, self.folder, self.only_favorites):
            self.render()

    def first_result(self, *_):
        self.search_changed()
        if self.results:
            self.launch(self.results[0])
    def context(self, widget, aid, folder):
        pop = Gtk.Popover()
        pop.set_parent(widget)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=STYLE['context_spacing'])
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                   min_content_width=STYLE['context_min_width'],
                                   propagate_natural_width=True,
                                   propagate_natural_height=True, max_content_height=360)
        scroll.set_child(box)
        pop.set_child(scroll)
        def add(text, fn):
            def run():
                pop.popdown()
                GLib.idle_add(lambda: (fn(), False)[1])
            button = self.button(text, run)
            label = button.get_child()
            label.set_ellipsize(Pango.EllipsizeMode.NONE)
            label.set_wrap(True)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            box.append(button)
        pop.connect('closed', lambda p: p.unparent())
        if aid:
            add(self.tr['launch'], lambda: self.launch(aid))
            add(self.tr['unfav'] if aid in self.layout.data['favorites'] else self.tr['fav'], lambda: self.toggle_favorite(aid))
            add(self.tr['new'] + '…', lambda: self.name_dialog(ids=[aid]))
            for name in self.layout.data['folders']:
                add(self.tr['move'] + ' ' + name, lambda n=name: self.move(aid, n))
            add(self.tr['remove'], lambda: self.move(aid, None))
            app = self.apps[aid]
            if hasattr(app, 'list_actions'):
                for action in app.list_actions():
                    add(app.get_action_name(action), lambda a=action: self.launch(aid, a))
        else:
            add(self.tr['rename'] + '…', lambda: self.name_dialog(old=folder))
            add(self.tr['ungroup'], lambda: self.delete_folder(folder))
        pop.popup()
    def move(self, aid, folder):
        self.layout.move(aid, folder, save=False)
        if not self.save_layout():
            return False
        self.render()
        return True
    def toggle_favorite(self, aid):
        favorites = self.layout.data['favorites']
        favorites.remove(aid) if aid in favorites else favorites.append(aid)
        if self.save_layout():
            self.render()
    def delete_folder(self, folder):
        del self.layout.data['folders'][folder]
        if self.save_layout():
            self.go_back()
    def name_dialog(self, old=None, ids=None):
        dialog = Gtk.Popover(autohide=True)
        dialog.set_parent(self.search_bar)
        dialog.set_size_request(STYLE['dialog_width'], -1)
        dialog.connect('closed', lambda p: p.unparent())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=STYLE['dialog_spacing'])
        for side in ('top', 'bottom', 'start', 'end'): getattr(box, 'set_margin_' + side)(STYLE['dialog_margin'])
        dialog.set_child(box)
        entry = Gtk.Entry(text=old or '', placeholder_text=self.tr['folder_name'])
        box.append(entry)
        error = Gtk.Label(wrap=True, max_width_chars=30)
        error.add_css_class('error')
        box.append(error)
        def save(*_):
            name = entry.get_text().strip()
            folders = self.layout.data['folders']
            if not name or (name in folders and name != old):
                error.set_text(self.tr['invalid'])
                return
            if old:
                folders[name] = folders.pop(old)
            else:
                folders[name] = []
                for aid in ids or []: self.layout.move(aid, name, save=False)
            if not self.save_layout(error):
                return
            if old and self.folder == old:
                self.folder = name
            dialog.popdown()
            self.render()
        entry.connect('activate', save)
        box.append(self.button(self.tr['save'], save))
        box.append(self.button(self.tr['cancel'], dialog.popdown))
        dialog.popup()
        entry.grab_focus()
        entry.select_region(0, -1)

if __name__ == '__main__':
    if '--check' in sys.argv:
        from src.instance import Instance
        errors = []
        provider = Gtk.CssProvider()
        provider.connect('parsing-error', lambda _, section, error: errors.append(str(error)))
        provider.load_from_path(str(BASE / 'src/styles/style.css'))
        if errors:
            sys.exit('\n'.join(errors))
        if not all(strings.keys() == LANGUAGES['en'].keys() for strings in LANGUAGES.values()):
            sys.exit('Incomplete language catalog')
        print(f'Launcher {CODE_VERSION}: dependencies, sizes, CSS and translations loaded')
        sys.exit(0)
    print(f'APP_GRID_START version={CODE_VERSION} pid={os.getpid()}', flush=True)
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        sys.exit('Wayland is unavailable. Run the launcher in a terminal inside Hyprland.')
    if not LayerShell.is_supported():
        sys.exit('This Wayland session does not support layer-shell.')
    print('APP_GRID_WAYLAND_OK', flush=True)
    from src.instance import Instance
    instance = Instance()
    try:
        if not instance.claim_or_toggle():
            sys.exit(0)
        print('APP_GRID_INSTANCE_OK', flush=True)
        app = Menu()
        loop = GLib.MainLoop()
        source = instance.watch(GLib, app.do_activate)
        try:
            app.do_activate()
            loop.run()
        finally:
            GLib.source_remove(source)
    finally:
        instance.close()
