"""Strict V2 CLI integration: real synthetic bytes; no editorial approval or user upload."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from ret.evidence import make_evidence

REPO = Path(__file__).resolve().parents[1]


class V2IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.refs = cls.root / 'refs'
        cls.assets = cls.root / 'assets'
        cls.refs.mkdir()
        cls.assets.mkdir()
        notes = []
        for i, shade in enumerate(('#223344', '#433552')):
            p = cls.refs / f'lens-{i}.png'
            im = Image.new('RGB', (320, 180), shade)
            d = ImageDraw.Draw(im)
            d.ellipse((115, 30, 205, 150), outline='#b7eaf5', fill='#37516a', width=8)
            d.line((8, 20, 115, 90, 208, 90, 310, 90), fill='#ffb748', width=5)
            im.save(p)
            notes.append({'image_sha256': cls.sha(p), 'regions': [
                {'category':'subject', 'bbox':[.35,.16,.3,.68],
                 'literal_content':'A glass optical lens concentrates light into a single focus line.',
                 'tags':['lens','glass','light','focus','optical-lens']},
                {'category':'effects','bbox':[.025,.1,.94,.42],
                 'literal_content':'Light rays converge into a single focused beam.',
                 'tags':['light','rays','focus','beam']}],
                'unknown':['Synthetic test fixture built from known pixels, not independent visual review.']})
        cls.notes = cls.write('notes.json',notes)
        cls.corpus = cls.root / 'corpus.json'
        cls.ann = cls.root / 'annotations.json'
        cls.cli('corpus',cls.refs,'--out',cls.corpus)
        cls.cli('annotations','--evidence',cls.corpus,'--input',cls.notes,'--out',cls.ann)
        assert cls.read(cls.ann)['observations']['complete']
        cls.topic = 'Focus discipline'
        cls.one = cls.candidate('one',cls.topic,'FOCUS NOW','#15314b')
        cls.two = cls.candidate('two',cls.topic,'CHOOSE FOCUS','#503225')
        cls.other = cls.candidate('other','Focus habits','TRAIN FOCUS','#235148')

    @staticmethod
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def read(path):
        return json.loads(path.read_text(encoding='utf-8'))

    @classmethod
    def write(cls,name,data):
        path=cls.root/name
        path.write_text(json.dumps(data),encoding='utf-8')
        return path

    @classmethod
    def cli(cls,*args,expected=0):
        p=subprocess.run([sys.executable,'-B','-m','ret',*map(str,args)],cwd=REPO,
                         capture_output=True,encoding='utf-8',errors='replace',timeout=120)
        if p.returncode != expected:
            raise AssertionError(f'{p.returncode} != {expected}: {p.stdout}\n{p.stderr}')
        return p

    @classmethod
    def candidate(cls,stem,topic,title,color,brief=None):
        if brief is None:
            brief=cls.root/(stem+'-brief.json')
            cls.cli('brief',topic,'--title',title,'--evidence',cls.corpus,
                    '--annotations',cls.ann,'--out',brief)
        plan=cls.root/(stem+'-plan.json')
        cls.cli('studio-plan','--brief',brief,'--count','1','--out',plan)
        direction=cls.read(plan)['observations']['directions'][0]['direction_id']
        recipe=cls.write(stem+'-recipe.json',{'topic':topic,'title':title,'width':1280,'base':color,
            'layers':[{'type':'rectangle','bbox':[.58,.2,.3,.5],'color':'#d6a65a'},
                      {'type':'text','bbox':[.06,.18,.46,.55],'text':title,'size':.11,
                       'min_size':.06,'stroke':.002,'align':'left','color':'#fff4dc'}]})
        img=cls.root/(stem+'.jpg'); record=cls.root/(stem+'-render.json')
        cls.cli('compose',recipe,'--brief',brief,'--asset-root',cls.assets,'--out',img,
                '--record',record,'--studio-plan',plan,'--direction',direction,
                '--art-direction-note','Synthetic original shape illustrates fixture focus mechanism; no editorial claim is made.')
        paths={}
        with Image.open(img) as im:
            for w in (320,160):
                p=cls.root/f'{stem}-{w}.png'; im.convert('RGB').resize((w,w*9//16),Image.Resampling.LANCZOS).save(p)
                paths[f'preview_{w}']=p.name
        return {'path':img.name,'render_record':record.name,'brief':brief.name,'studio_plan':plan.name,
                'creator_id':'synthetic-fixture-creator',**paths}

    def batch(self,stem,rows,*,ann=True):
        manifest=self.write(stem+'-manifest.json',{'candidates':rows})
        out=self.root/(stem+'-qa.json')
        evidence=[self.corpus,self.ann] if ann else [self.corpus]
        p=self.cli('batch-quality','--manifest',manifest,'--evidence',*evidence,
                   '--require-studio','--out',out,expected=2)
        return p,self.read(out)['observations'] if out.exists() else None

    def test_valid_structural_pipeline_is_not_visual_approval(self):
        _,res=self.batch('valid',[self.one,self.two])
        self.assertTrue(res['studio_graph_complete'])
        self.assertTrue(res['studio_annotation_coverage_complete'])
        self.assertTrue(res['studio_all_candidate_renders_covered'])
        self.assertEqual(res['candidate_count'],2)
        self.assertNotEqual(res['disposition'],'eligible_for_editorial_selection')
        self.assertTrue(all(r['visual_review']['status']=='missing' for r in res['candidate_results']))
        self.assertTrue(all(r['studio_binding']['status']=='declared_valid' for r in res['candidate_results']))

    def test_missing_annotation_parent_in_supplied_graph_blocks(self):
        _,res=self.batch('missing-ann',[self.one,self.two],ann=False)
        self.assertEqual(res['disposition'],'blocked')
        self.assertFalse(res['studio_graph_complete'])
        self.assertFalse(res['studio_all_candidate_renders_covered'])

    def test_rehashed_brief_with_injected_notes_without_parent_is_blocked(self):
        b=self.read(self.root/self.two['brief'])
        ann_id=self.read(self.ann)['evidence_id']
        self.assertTrue(b['observations']['supplied_visual_annotations'])
        forged=make_evidence('brief',b['source'],b['observations'],b['limitations'],
                             [p for p in b['parents'] if p!=ann_id])
        p=self.write('injected-brief.json',forged)
        # Rehashing produces a syntactically intact envelope, not valid ancestry.
        self.cli('verify',p)
        injected=self.candidate('injected',self.topic,'CHOOSE FOCUS','#443a2b',brief=p)
        _,res=self.batch('injected-batch',[self.one,injected])
        self.assertEqual(res['disposition'],'blocked')
        self.assertFalse(res['studio_graph_complete'])
        self.assertFalse(res['studio_all_candidate_renders_covered'])

    def test_wrong_plan_and_direction_fail_cli_before_writing_qa(self):
        wrong=dict(self.two,studio_plan=self.one['studio_plan'])
        p,res=self.batch('wrong-plan',[self.one,wrong])
        self.assertIsNone(res)
        self.assertIn('actual brief and studio plan',p.stderr)
        render=self.read(self.root/self.two['render_record'])
        render['observations']['studio_contract']['direction_id']='unknown-synthetic-direction'
        altered=make_evidence('render',render['source'],render['observations'],render['limitations'],render['parents'])
        path=self.write('wrong-direction-render.json',altered)
        p,res=self.batch('wrong-direction',[self.one,dict(self.two,render_record=path.name)])
        self.assertIsNone(res)
        self.assertIn('Direction',p.stderr)

    def test_mixed_topics_are_blocked_even_with_valid_graph(self):
        _,res=self.batch('mixed',[self.one,self.other])
        self.assertTrue(res['studio_graph_complete'])
        self.assertTrue(res['studio_all_candidate_renders_covered'])
        self.assertEqual(res['disposition'],'blocked')
        self.assertTrue(any('same topic' in x['reason'] for x in res['blocking_reasons']))


if __name__=='__main__':
    unittest.main()
