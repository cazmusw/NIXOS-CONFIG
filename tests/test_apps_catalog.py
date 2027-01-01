import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools/mosaic-updater'))
import apps_catalog as api


class CatalogFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/'settings').mkdir()
        for name in ('flake.lock', 'flake.nix', 'settings/package-sources.json'):
            (self.root/name).write_text('{}')
        self.pins = {'stable': 'aa', 'unstable': 'bb', 'nixpkgs-extra': 'cc'}
        self.calls = []
        self.cat = api.Catalog(self.root, self.ctx, self.eval)

    def ctx(self, root):
        return {'system':'x86_64-linux', 'channels':{s:dict(input=s,revision=v) for s,v in self.pins.items()}}

    def eval(self, root, source, prefix='', packages=None, details=False):
        self.calls.append((source, prefix, packages, details))
        if packages is None:
            return ['use-foo', 'foos', 'foo', 'foo', 'other']
        return {n: {'available':True,'version': '2' if source=='nixpkgs-extra' else '1',
                    'protected':False,'grouped':False, **({'description':'help'} if details else {})} for n in packages}

    def test_namespace_order_pages_all_pins_lazy_card(self):
        t = self.cat.begin('pkgs.ns.Foo')
        first = self.cat.page(t, limit=2)
        self.assertEqual([r['attribute'] for r in first['rows']], ['ns.foo','ns.foos'])
        self.assertEqual(first['rows'][0]['versions']['nixpkgs-extra'], '2')
        self.assertEqual(first['next_offset'], 2)
        self.assertEqual(self.cat.page(t, offset=2)['rows'][0]['attribute'],'ns.use-foo')
        self.assertFalse(any(c[-1] for c in self.calls))
        self.assertEqual(self.cat.card('ns.foo','stable')['description'],'help')
        self.assertEqual(sum(c[-1] for c in self.calls),1)
        with self.assertRaises(ValueError):
            self.cat.card('ns.foo','vibeshell')
        with self.assertRaises(ValueError):
            self.cat.page(self.cat.begin('foo.$bad'))
        with self.assertRaises(ValueError):
            self.cat.page(t,limit=25)

    def test_source_selective_invalidation(self):
        self.cat.page(self.cat.begin('foo'))
        self.calls.clear()
        self.pins['unstable']='new'
        (self.root/'flake.lock').write_text('{"new":1}')
        second = self.cat.page(self.cat.begin('foo'))
        self.assertIsNotNone(second)
        self.assertEqual(set(c[0] for c in self.calls),{'unstable'})

    def test_late_worker_is_ignored(self):
        entered, finish = threading.Event(),threading.Event()
        def slow(*args, **kwargs):
            entered.set()
            finish.wait(2)
            return self.eval(*args,**kwargs)
        self.cat = api.Catalog(self.root,self.ctx, slow)
        t = self.cat.begin('foo')
        result=[]
        th=threading.Thread(target=lambda:result.append(self.cat.page(t)))
        th.start(); self.assertTrue(entered.wait(2))
        u = self.cat.begin('other')
        finish.set(); th.join(3)
        self.assertEqual(result,[None])
        self.assertEqual(self.cat.page(u)['rows'][0]['attribute'],'other')


class Provenance(unittest.TestCase):
    def test_three_states_and_same_name_not_installed(self):
        saved={'packages':{'player':{'attribute':'vlc','source':'stable'}},
               'choices':{'player':'unstable'}}
        draft={'packages':{'player':{'attribute':'vlc','source':'stable'},'x':{'source':'stable'}}}
        path='/nix/store/'+'a'*32+'-vlc-3'
        evidence={'section':'packages','attribute':'vlc','source':'unstable',
                  'outPath':path,'desiredVersion':'3','inSystemProfile':True}
        desired={'packages':{'player':evidence}}
        rows=api.inventory_rows(saved,draft,desired,{'packages':{'player':evidence}}, {path},
                ({'id':'vlc.desktop','title':'player','outPath':'/other'},))
        r=next(r for r in rows if r['section']=='packages' and r['key']=='player')
        self.assertTrue(r['active']); self.assertEqual(r['version'],'3')
        self.assertTrue(r['declared']); self.assertTrue(r['drafted'])
        self.assertNotEqual(r['desktop_ids'],['vlc.desktop'])
        x=next(r for r in rows if r['key']=='x')
        self.assertFalse(x['declared']);self.assertTrue(x['drafted'])
        self.assertIsNone(x['active'])
        external=next(r for r in rows if r['section']=='external')
        self.assertFalse(external['editable'])
        for manifest, refs in (({}, {path}),({'packages':{'other':evidence}}, {path}),({'packages':{'player':evidence}},set())):
            r=next(r for r in api.inventory_rows(saved,draft,desired,manifest,refs,()) if r['section']=='packages' and r['key']=='player')
            self.assertIsNot(r['active'],True)


class InventorySources(unittest.TestCase):
    def test_external_profile_and_conservative_origin(self):
        path='/nix/store/'+'a'*32+'-vlc-3'
        live={'packages':{'vlc':{'section':'packages','attribute':'vlc','source':'unstable',
                'desiredVersion':'3','outPath':path,'inSystemProfile':True}}}
        desired={'packages':{'vlc':dict(live['packages']['vlc'],source='stable')}}
        doc={'packages':{'vlc':{'source':'stable'}}}
        rows=api.inventory_rows(doc,doc,desired,live,{path},profiles=[{'id':'vlc','paths':[path]}])
        self.assertTrue(rows[0]['source_changed'])
        self.assertEqual(rows[1]['section'],'user-profile')
        self.assertFalse(rows[1]['editable'])
        # Title equality cannot supply missing source identity.
        del live['packages']['vlc']['source']
        rows=api.inventory_rows(doc,doc,desired,live,{path})
        self.assertIsNone(rows[0]['active'])

    def test_no_nix_is_unknown_and_still_lists_project(self):
        doc={'packages':{'x':{'source':'stable'}}}
        with patch.object(api,'_eval',side_effect=FileNotFoundError('nix')):
            r=api.inventory(Path('/does-not-exist'),doc,doc,desktops=[],profiles=[])
        self.assertIsNone(r[0]['active'])
        self.assertEqual(r[0]['key'],'x')
        self.assertIn('nix',r[0]['diagnostic'])

    def test_equal_keys_in_distinct_sections_do_not_alias(self):
        path='/nix/store/'+'a'*32+'-thing-1'
        other='/nix/store/'+'b'*32+'-thing-1'
        common={'key':'thing','attribute':'thing','source':'stable','desiredVersion':'1','inSystemProfile':True}
        desired={'packages':{'thing':dict(common,section='packages',storePath=other)},
                 'local':{'thing':dict(common,section='local',source='local',storePath=path)}}
        doc={'packages':{'thing':{'source':'stable'}},'local':{'thing':{'recipe':'foo'}}}
        rows=api.inventory_rows(doc,doc,desired,desired,{path})
        local,pkg=rows
        self.assertTrue(local['active'])
        self.assertIsNone(pkg['active'])

    def test_private_project_files_do_not_reach_nix_eval_including_legacy(self):
        with tempfile.TemporaryDirectory() as dirname:
            root=Path(dirname)
            (root/'flake.nix').write_text('{}')
            (root/'flake.lock').write_text('{}')
            (root/'private.unclassified').write_text('not a project input')
            with patch.object(api.backend,'command') as cmd:
                with self.assertRaises(RuntimeError):
                    api.backend.catalog(root)
                cmd.assert_not_called()

    def test_project_input_digest_rejects_nonregular_and_symlinked_parents(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            (root/'fixture').mkdir()
            (root/'fixture'/'package-sources.json').write_text('{}')
            (root/'settings').symlink_to(root/'fixture',target_is_directory=True)
            with self.assertRaises((ValueError,OSError)):
                api.project_input(root,'settings/package-sources.json')

    def test_module_requires_exact_active_generation_closure_binding(self):
        path='/nix/store/'+'a'*32+'-font-2'
        manifest={'packages':{'f':{'key':'f','attribute':'f','source':'stable','section':'packages','storePath':path,
                  'desiredVersion':'2','inSystemProfile':False,'inActiveComposition':True,'moduleBindings':['fonts.packages']}}}
        doc={'packages':{'f':{'source':'stable'}}}
        [unknown]=api.inventory_rows(doc,doc,manifest,manifest,set(),module_refs=set())
        self.assertIsNone(unknown['active'])
        [bound]=api.inventory_rows(doc,doc,manifest,manifest,set(),module_refs={path})
        self.assertTrue(bound['active'])
        self.assertEqual(bound['provenance'],'module')
        self.assertEqual(bound['module_bindings'],['fonts.packages'])

class NixReadBoundary(unittest.TestCase):
    def assert_locked_pure(self, argv):
        argv=list(argv)
        for option,value in (('allow-import-from-derivation','false'),('accept-flake-config','false'),
                             ('pure-eval','true')):
            i=argv.index(option)
            self.assertEqual(argv[i-1:i+2],['--option',option,value])
        self.assertNotIn('--impure',argv)

    def test_metadata_eval_never_allows_builds_or_flake_config(self):
        with patch.object(api.backend,'command',return_value='{}') as command:
            api._eval_clean(Path('/synthetic'),'mosaicApplications')
        argv=command.call_args.args
        self.assert_locked_pure(argv)
        self.assertIn('--no-write-lock-file',argv)
        self.assertIn('--no-update-lock-file',argv)

    def test_channel_update_only_updates_in_private_copy(self):
        with patch.object(api.backend,'command') as command:
            api.backend.update_inputs(Path('/private/snapshot'),'nixpkgs')
        argv=command.call_args.args
        self.assert_locked_pure(argv)
        self.assertEqual(argv[-3:],('--flake','path:.','nixpkgs'))
        self.assertEqual(command.call_args.kwargs['cwd'],Path('/private/snapshot'))

    def test_project_nix_commands_ignore_inherited_eval_settings(self):
        from unittest.mock import Mock
        with patch.dict('os.environ',{'NIX_CONFIG':'allow-import-from-derivation = true',
                                      'NIX_PATH':'arbitrary','NIX_REMOTE':'arbitrary','GITHUB_TOKEN':'secret'}):
            with patch.object(api.backend.subprocess,'run',return_value=Mock(returncode=0,stdout='{}')) as run:
                api._eval_clean(Path('/synthetic'),'mosaicApplications')
                env=run.call_args.kwargs['env']
                for variable in ('NIX_CONFIG','NIX_PATH','NIX_REMOTE','GITHUB_TOKEN'):
                    self.assertNotIn(variable,env)
