"""Non-graphical regressions: run with python -m unittest discover -s tests."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('launcher', BASE / 'main.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

class App:
    def __init__(self, name, description=''):
        self.name, self.description = name, description
    def get_display_name(self): return self.name
    def get_description(self): return self.description

class LauncherTests(unittest.TestCase):
    def test_damaged_layout_is_preserved_on_first_edit(self):
        from contextlib import redirect_stderr
        import io
        for raw in (b'{', b'[]', b'{"folders":{"A":1}}', b'{"favorites":"wrong"}', bytes([255])):
            with tempfile.TemporaryDirectory() as folder, redirect_stderr(io.StringIO()):
                path = Path(folder) / 'layout.json'
                path.write_bytes(raw)
                layout = launcher.Layout(path)
                self.assertEqual(path.read_bytes(), raw)
                layout.data['language'] = 'uk'
                layout.save()
                layout.save()
                self.assertEqual([p.read_bytes() for p in path.parent.glob('layout.invalid-*')], [raw])
                self.assertEqual(launcher.Layout(path).data['language'], 'uk')

    def test_failed_write_keeps_disk_and_memory_consistent(self):
        from unittest.mock import Mock, patch
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'layout.json'
            layout = launcher.Layout(path)
            layout.save()
            with patch.object(launcher, 'Layout', return_value=layout):
                menu = launcher.Menu()
            menu.status = Mock()
            with patch.object(launcher.os, 'replace', side_effect=OSError('Disk full')):
                menu.toggle_favorite('app.desktop')
            menu.status.set_text.assert_called_once_with('Disk full')
            self.assertEqual(menu.layout.data, launcher.Layout(path).data)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_double_tap_timeout_and_reset(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder, patch.dict(launcher.os.environ, XDG_RUNTIME_DIR=folder):
            with patch.object(launcher.time, 'monotonic', side_effect=[1, 1.2, 1.3, 2, 2.1]):
                self.assertEqual([launcher.double_tap() for _ in range(5)],
                                 [False, True, False, False, True])

    def test_language_catalogs(self):
        codes = 'bg cs da de el en es et fi fr ga hr hu it lt lv mt nl pl pt ro sk sl sv uk'
        self.assertEqual(set(launcher.LANGUAGES), set(codes.split()))
        for code, strings in launcher.LANGUAGES.items():
            with self.subTest(code=code):
                self.assertEqual(strings.keys(), launcher.LANGUAGES['en'].keys())
                self.assertTrue(all(value.strip() for value in strings.values()))

    def test_language_change_preserves_layout_and_search(self):
        from unittest.mock import Mock, patch
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'layout.json'
            layout = launcher.Layout(path)
            layout.data.update(folders={'Мої': ['app.desktop']}, favorites=['app.desktop'])
            layout.save()
            with patch.object(launcher, 'Layout', return_value=layout):
                menu = launcher.Menu()
            self.assertEqual(menu.language, 'en')
            menu.refresh_language, menu.render, menu.search = Mock(), Mock(), Mock()
            menu.set_language('uk')
            menu.refresh_language.assert_called_once()
            menu.render.assert_called_once()
            menu.search.set_text.assert_not_called()
            saved = launcher.Layout(path)
            self.assertEqual(saved.data, {'language': 'uk', 'folders': {'Мої': ['app.desktop']},
                                          'favorites': ['app.desktop']})
            with patch.object(launcher, 'Layout', return_value=saved):
                self.assertEqual(launcher.Menu().tr['apps'], 'Програми')

    def test_reopening_focuses_search(self):
        from unittest.mock import Mock, patch
        menu = launcher.Menu.__new__(launcher.Menu)
        menu.win, menu.search, menu.css, menu.render = Mock(), Mock(), Mock(), Mock()
        menu.win.get_visible.return_value = False
        with patch.object(launcher.Gio.AppInfo, 'get_all', return_value=[]):
            menu.do_activate()
        menu.win.set_focus.assert_called_once_with(menu.search)
        menu.win.present.assert_called_once()

    def test_typing_from_tile_forwards_first_key_once(self):
        from unittest.mock import Mock
        gdk = launcher.Gdk
        menu = launcher.Menu.__new__(launcher.Menu)
        menu.win, menu.search, menu.grid = Mock(), Mock(), Mock()
        tile, controller = Mock(), Mock()
        menu.tiles = [tile]
        tile.is_ancestor.return_value = False
        menu.win.get_focus.return_value = tile
        menu.focus_in_popup = lambda: False
        controller.forward.return_value = True
        for char, state in [('t', 0), ('Ї', gdk.ModifierType.SHIFT_MASK), ('2', 0)]:
            key = gdk.unicode_to_keyval(ord(char))
            self.assertTrue(menu.key(controller, key, 0, state))
            controller.forward.assert_called_once_with(menu.search)
            controller.forward.reset_mock()
        menu.search.set_position.assert_called_with(-1)
        self.assertFalse(menu.key(controller, gdk.KEY_v, 0, gdk.ModifierType.CONTROL_MASK))
        self.assertFalse(menu.key(controller, gdk.KEY_space, 0, 0))
        menu.win.get_focus.return_value = menu.search
        self.assertFalse(menu.key(controller, gdk.KEY_t, 0, 0))
        menu.win.get_focus.return_value = tile
        menu.focus_in_popup = lambda: True
        self.assertFalse(menu.key(controller, gdk.KEY_t, 0, 0))
        controller.forward.assert_not_called()

    def test_keyboard_navigation_and_activation(self):
        from unittest.mock import Mock
        gdk = launcher.Gdk
        menu = launcher.Menu.__new__(launcher.Menu)
        menu.win, menu.panel, menu.search = Mock(), Mock(), Mock()
        menu.focus_in_popup = lambda: False
        menu.grid = Mock()
        menu.columns = 4
        menu.tiles = [Mock() for _ in range(6)]
        for tile in menu.tiles:
            tile.is_ancestor.return_value = False
        menu.win.get_focus.return_value = menu.search
        menu.search.get_text.return_value = 'te'
        self.assertFalse(menu.key(None, gdk.KEY_k, 0, gdk.ModifierType.CONTROL_MASK))
        for arrow in (gdk.KEY_Right, gdk.KEY_Left, gdk.KEY_Up):
            self.assertTrue(menu.key(None, arrow, 0, 0))
            menu.grid.select_child.assert_called_with(menu.tiles[0].get_parent())
        menu.tiles[0].grab_focus.reset_mock()
        self.assertTrue(menu.key(None, gdk.KEY_Down, 0, 0))
        menu.tiles[0].grab_focus.assert_called_once()
        for start, key, end in [(0, gdk.KEY_Right, 1), (1, gdk.KEY_Left, 0),
                                (3, gdk.KEY_Down, 5), (5, gdk.KEY_Up, 1)]:
            menu.win.get_focus.return_value = menu.tiles[start]
            menu.tiles[end].grab_focus.reset_mock()
            self.assertTrue(menu.key(None, key, 0, 0))
            menu.tiles[end].grab_focus.assert_called_once()
            menu.grid.select_child.assert_called_with(menu.tiles[end].get_parent())
        menu.grid.select_child.reset_mock()
        for index, arrow in [(3, gdk.KEY_Right), (4, gdk.KEY_Left), (5, gdk.KEY_Down)]:
            menu.win.get_focus.return_value = menu.tiles[index]
            self.assertTrue(menu.key(None, arrow, 0, 0))
        menu.grid.select_child.assert_not_called()
        menu.win.get_focus.return_value = menu.tiles[1]
        for key in (gdk.KEY_Return, gdk.KEY_KP_Enter):
            self.assertTrue(menu.key(None, key, 0, 0))
            menu.tiles[1].emit.assert_called_once_with('clicked')
            menu.tiles[1].emit.reset_mock()
        menu.key(None, gdk.KEY_Up, 0, 0)
        menu.search.grab_focus.assert_called_once()
        menu.focus_in_popup = lambda: True
        self.assertFalse(menu.key(None, gdk.KEY_Return, 0, 0))

    def test_click_outside_search_releases_focus_without_clearing(self):
        from unittest.mock import Mock
        menu = launcher.Menu.__new__(launcher.Menu)
        menu.win, menu.panel, menu.search, menu.search_bar = Mock(), Mock(), Mock(), Mock()
        menu.focus_in_popup = lambda: False
        menu.win.get_focus.return_value = menu.search
        gesture = Mock()
        gesture.get_current_button.return_value = launcher.Gdk.BUTTON_PRIMARY
        menu.win.pick.return_value = menu.search
        menu.search.is_ancestor.return_value = True
        menu.on_window_press(gesture, 1, 12, 12)
        menu.panel.grab_focus.assert_not_called()
        menu.win.pick.return_value = menu.panel
        menu.panel.is_ancestor.return_value = False
        menu.on_window_press(gesture, 1, 20, 80)
        menu.panel.grab_focus.assert_called_once()
        menu.search.set_text.assert_not_called()
        gesture.set_state.assert_not_called()

    def test_geometry_with_scaled_logical_resolutions(self):
        for resolution in [(3840,2160),(1920,1080),(1280,720),(960,540),(800,600),(640,480),(480,640)]:
            with self.subTest(resolution=resolution):
                w,h,cols=launcher.panel_geometry(*resolution,launcher.STYLE)
                self.assertLessEqual(w,resolution[0]-32)
                self.assertLessEqual(h,resolution[1]-32)
                self.assertGreaterEqual(cols,1)
                self.assertLessEqual(cols,4)
        self.assertEqual(launcher.panel_geometry(1920,1080,launcher.STYLE),(1000,680,4))
        self.assertLess(launcher.panel_geometry(480,640,launcher.STYLE)[2],4)

    def test_search_folders_favorites_and_original_names(self):
        apps={'a.desktop':App('Android Studio'), 'x.desktop':App('XAMPP Manager'),
              'uk.desktop':App('Нотатки','Текстовий редактор')}
        state={'folders':{'Робота':['x.desktop','missing.desktop']}, 'favorites':['uk.desktop']}
        self.assertEqual(launcher.matching_apps(apps,state),['a.desktop','uk.desktop'])
        self.assertEqual(launcher.matching_apps(apps,state,folder='Робота'),['x.desktop'])
        self.assertEqual(launcher.matching_apps(apps,state,favorites=True),['uk.desktop'])
        self.assertEqual(launcher.matching_apps(apps,state,'XAMPP'),['x.desktop'])
        self.assertEqual(launcher.matching_apps(apps,state,'РЕДАКТОР'),['uk.desktop'])
        self.assertEqual(launcher.matching_apps(apps,state,'absent'),[])
        self.assertEqual(apps['x.desktop'].get_display_name(),'XAMPP Manager')

    def test_search_prioritizes_name_prefix_and_enter_uses_first_result(self):
        from unittest.mock import Mock
        apps = {'audio.desktop': App('Audio Player', 'Test playback'),
                'editor.desktop': App('Text Editor'), 'steam.desktop': App('Steam'),
                'te.desktop': App('Another app'), 'telegram.desktop': App('Telegram')}
        state = {'folders': {'Social': ['telegram.desktop']}, 'favorites': []}
        results = launcher.matching_apps(apps, state, 'te')
        self.assertEqual(results[:2], ['telegram.desktop', 'editor.desktop'])
        menu = launcher.Menu.__new__(launcher.Menu)
        menu.results = results
        menu.search_changed = Mock()
        menu.launch = Mock()
        menu.first_result()
        menu.launch.assert_called_once_with('telegram.desktop')

    def test_search_spacing_and_exact_name(self):
        apps = {'game.desktop': App('A game', 'Steam'),
                'steam.desktop': App('Steam'), 'chat.desktop': App('ChatGPT'),
                'chrome.desktop': App('Google Chrome')}
        state = {'folders': {}, 'favorites': []}
        for query, expected in [(' STEAM ', 'steam.desktop'), ('chat  gpt', 'chat.desktop'),
                                ('chrome google', 'chrome.desktop')]:
            self.assertEqual(launcher.matching_apps(apps, state, query)[0], expected)

    def test_large_collection_and_long_names(self):
        apps={f'{i}.desktop':App(f'{i:04d} '+('Довга назва програми ' * 12)) for i in range(1500)}
        state={'folders':{},'favorites':[]}
        self.assertEqual(len(launcher.matching_apps(apps,state)),1500)
        self.assertEqual(launcher.matching_apps(apps,state,'1499'),['1499.desktop'])
        self.assertEqual(launcher.matching_apps({},state),[])

    def test_layout_roundtrip_move_without_duplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'layout.json'
            layout=launcher.Layout(path)
            layout.data['folders']={'Ігри':[], 'Робота':[]}
            layout.move('a.desktop','Ігри')
            layout.move('a.desktop','Ігри')
            layout.move('a.desktop','Робота')
            self.assertEqual(layout.data['folders'],{'Ігри':[],'Робота':['a.desktop']})
            layout.data['favorites'].append('a.desktop')
            layout.save()
            self.assertEqual(launcher.Layout(path).data,layout.data)
            layout.move('a.desktop')
            self.assertEqual(layout.data['folders']['Робота'],[])
            self.assertEqual(layout.data['favorites'],['a.desktop'])

    def test_search_ink_is_complete_and_moves_with_offset(self):
        import cairo
        def rows(text, height, offset):
            surface = cairo.ImageSurface(cairo.FORMAT_A8, 240, height)
            cr = cairo.Context(surface)
            layout = launcher.PangoCairo.create_layout(cr)
            layout.set_font_description(launcher.Pango.FontDescription.from_string('Rubik 14px'))
            layout.set_text(text, -1)
            launcher.paint_search(cr, layout, height, offset)
            data = surface.get_data()
            return [sum(data[y*240:(y+1)*240]) for y in range(height)]

        for text in ('Search apps…', 'ChatGPT', 'gpt', 'Їжак', 'Їру'):
            with self.subTest(text=text):
                normal = rows(text, 24, 0)
                lower = rows(text, 24, 1)
                self.assertGreater(sum(lower), 0)
                self.assertEqual(lower, [0] + normal[:-1])
                self.assertEqual(lower, rows(text, 48, 1)[12:36])
                self.assertEqual(lower[0] + lower[-1], 0)

    def test_css_and_size_tokens(self):
        provider=launcher.Gtk.CssProvider()
        errors=[]
        provider.connect('parsing-error',lambda p,s,e: errors.append(str(e)))
        provider.load_from_path(str(BASE/'src/styles/style.css'))
        self.assertEqual(errors,[])
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'variables.css'
            path.write_text(':root { --window-width: 850px; --grid-columns: 3; }')
            self.assertEqual(launcher.read_sizes(path)['window_width'],850)
            self.assertEqual(launcher.read_sizes(path)['grid_columns'],3)
            path.write_text(':root { --grid-columns: 0; }')
            with self.assertRaises(ValueError):launcher.read_sizes(path)

if __name__=='__main__':unittest.main()
