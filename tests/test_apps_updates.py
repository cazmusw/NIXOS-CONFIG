from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools/mosaic-updater'))
import apps_updates as up
from manifest import pack


class Previews(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for folder in ('settings','versions'):
            (self.root/folder).mkdir()
        hash_='sha256-'+'A'*43+'='
        self.lock={'version':7,'root':'root','nodes':{'root':{'inputs':{'nixpkgs':'n','vibeshell':'v'}},
            'n':{'original':{'owner':'NixOS','repo':'nixpkgs','ref':'stable','type':'github'},
                 'locked':{'rev':'a'*40,'narHash':hash_}},
            'v':{'original':{'owner':'alice','repo':'Shell','ref':'release/main','type':'github'},
                 'locked':{'rev':'b'*40,'narHash':hash_}}}}
        for node in (self.lock['nodes']['n'],self.lock['nodes']['v']):
            node['locked'].update({k:node['original'][k] for k in ('owner','repo','type')})
        self.doc={'editor':{'name':'idea','version':'3','sha256':'old','buildNumber':'3.0','extra':9},
                  'shell':{'repo':'alice/Shell','ref':'release/main','rev':'b'*40,'narHash':hash_}}
        for name,doc in [('flake.lock',self.lock),('settings/package-sources.json',pack(self.doc))]:
            (self.root/name).write_text(json.dumps(doc))
        (self.root/'flake.nix').write_text('{}')
        self.obj=up.Updates(self.root)
        def run(root,name):
            self.assertNotEqual(root,self.root)
            value=json.loads((root/'flake.lock').read_text())
            node=value['nodes']['root']['inputs'][name]
            value['nodes'][node]['locked']['rev']='c'*40
            (root/'flake.lock').write_text(json.dumps(value))
        self.runner=patch.object(up.backend,'update_inputs',side_effect=run)
        self.runner.start(); self.addCleanup(self.runner.stop)

    def test_release_preview_and_queue_share_exact_unknown_numbers(self):
        from decimal import Decimal
        from project_model import ProjectModel
        from ui.queued import Bundles
        path=self.root/'settings/package-sources.json'
        exact='1.123456789012345678901234567890123456789'
        raw=json.dumps(pack(self.doc)).encode().replace(b'"extra": 9',b'"extra": '+exact.encode())
        self.assertIn(exact.encode(),raw)
        path.write_bytes(raw)
        release=up.backend.Release('4','https://download.jetbrains.com/idea/idea-4.tar.gz','a'*64,'4.0')
        with patch.object(up.backend,'upstream',return_value=release):
            item=self.obj.check_release('idea')
        proposal=item['changes'][0]
        self.assertIsInstance(proposal['before']['extra'],Decimal)
        self.assertEqual(proposal['before']['extra'],Decimal(exact))
        model=ProjectModel.open(self.root)
        Bundles().apply_manifest(model,proposal)
        self.assertEqual(model.document['editor']['version'],'4')
        self.assertEqual(model.document['editor']['extra'],Decimal(exact))
        self.assertIn(exact.encode(),model.plan().content)
        self.assertEqual(path.read_bytes(),raw)

    def test_scoped_channel_shows_all_changed_outpaths_and_no_project_writes(self):
        baseline=(self.root/'flake.lock').read_bytes()
        def info(root):
            old=json.loads((root/'flake.lock').read_text())['nodes']['n']['locked']['rev'][0]=='a'
            return {k:{'storePath':'/store/'+('1' if old else '2'),'desiredVersion':'1'} for k in ['a','b']}
        with patch.object(up,'context',return_value={'channels':{'stable':{'input':'nixpkgs','revision':'a'*40}}}), patch.object(up,'_packages',side_effect=info):
            row=self.obj.check_channel('stable')
            self.assertEqual(row['status'],'changed',row)
            self.assertEqual(set(x['key'] for x in row['affected']),{'a','b'})
            self.assertEqual(row['changes'][0]['file'],'flake.lock')
            self.assertEqual((self.root/'flake.lock').read_bytes(),baseline)
            self.assertEqual(self.obj.check_channel('unknown')['status'],'unavailable')

    def test_shell_updates_only_lock_and_checks_ref(self):
        row=self.obj.check_shell()
        self.assertEqual(row['status'],'changed',row)
        self.assertEqual(row['latest'],'c'*40)
        self.assertEqual(set(x['file'] for x in row['changes']),{'flake.lock'})
        for field in ("rev","narHash"):
            del self.doc["shell"][field]
        (self.root/"settings/package-sources.json").write_text(json.dumps(pack(self.doc)))
        self.assertEqual(self.obj.check_shell()["changes"],row["changes"])
        self.doc['shell']['ref']='wrong/ref'
        (self.root/'settings/package-sources.json').write_text(json.dumps(pack(self.doc)))
        self.assertIn(self.obj.check_shell()['status'],('error','unavailable'))
        self.assertEqual(json.loads((self.root/'flake.lock').read_text()),self.lock)

    def test_release_downgrade_and_failure_retains_last_success_without_queue(self):
        release=up.backend.Release('2','https://download.jetbrains.com/idea/idea-2.tar.gz','a'*64,'2.1')
        with patch.object(up.backend,'upstream',return_value=release):
            row=self.obj.check_release('idea')
            self.assertEqual(row['status'],'downgrade',row)
            change=row['changes'][0]
            self.assertEqual(change['file'],'settings/package-sources.json')
            self.assertEqual(change['after']['buildNumber'],'2.1')
            self.assertEqual(change['after']['extra'],9)
            self.assertEqual(change['after']['sha256'],'a'*64)
        with patch.object(up.backend,'upstream',side_effect=OSError('offline')):
            failed=self.obj.check_release('idea')
            self.assertEqual(failed['status'],'error')
            self.assertEqual(failed['latest'],'2')
            self.assertEqual(failed['last_success'],row['checked_at'])
            self.assertEqual(failed['changes'],[])
        self.assertEqual(json.loads((self.root/'settings/package-sources.json').read_text()),pack(self.doc))
        self.assertEqual(self.obj.check_release('unrecognised')['status'],'unavailable')


    def test_different_recipe_repo_never_gets_a_known_name_release(self):
        self.doc['packages']={'labwc':{'repo':'other/project','type':'github','release':{'version':'3','hash':'old'}}}
        (self.root/'settings/package-sources.json').write_text(json.dumps(pack(self.doc)))
        with patch.object(up.backend,'upstream') as upstream:
            row=self.obj.check_release('labwc')
            self.assertEqual(row['status'],'unavailable',row)
            upstream.assert_not_called()

    def test_non_target_input_changed_in_snapshot_is_rejected(self):
        def wrong(root,name):
            data=json.loads((root/'flake.lock').read_bytes())
            data['nodes']['n']['locked']['rev']='e'*40
            data['nodes']['v']['locked']['rev']='d'*40
            (root/'flake.lock').write_text(json.dumps(data))
        with patch.object(up.backend,'update_inputs',side_effect=wrong):
            row=self.obj.check_shell()
        self.assertEqual(row['changes'],[])
        self.assertIn('несвязанный',row['error'])

    def test_remote_failure_does_not_echo_credentials(self):
        with patch.object(up.backend,'upstream',side_effect=RuntimeError('https://user:token@private.invalid/secret?access_token=X')):
            row=self.obj.check_release('idea')
        self.assertNotIn('private.invalid',row['error'])
        self.assertNotIn('token',row['error'])
        self.assertEqual(row['changes'],[])

    def test_channel_includes_changed_local_images_and_direct_module_outputs(self):
        manifest={'packages':{},'local':{'one':{'section':'local','key':'one','storePath':'/one'}},
                  'editor':{'section':'editor','key':'ide','storePath':'/ide'},'shell':None}
        profile=[{'name':'module-tool','storePath':'/module','version':'1'}]
        with patch.object(up,'_eval_clean',side_effect=[manifest,profile]):
            result=up._packages(self.root)
        self.assertIn('local:one',result)
        self.assertIn('editor:ide',result)
        self.assertIn('system:module-tool',result)

    def test_version_scheme_change_is_not_declared_upgrade(self):
        self.doc['editor']['version']='4.1-preview'
        (self.root/'settings/package-sources.json').write_text(json.dumps(pack(self.doc)))
        rel=up.backend.Release('4.1-LTS','https://download.jetbrains.com/idea/idea-4.1-LTS.tar.gz','a'*64,'4.1')
        with patch.object(up.backend,'upstream',return_value=rel):
            self.assertEqual(self.obj.check_release('idea')['status'],'changed')
