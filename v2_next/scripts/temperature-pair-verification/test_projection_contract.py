"""Tool-contract boundaries only; no synthetic result is a model execution."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import time
import unittest

import projection_contract as c

ORIGINAL = Path(r'C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\8.3-required-output-state-r1\native-windows-preparation-r5\model')


class ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = (ORIGINAL/'TemperatureOutputHandover.tla').read_bytes()
        cls.cfg = (ORIGINAL/'direct5.cfg').read_bytes()

    def test_both_exact_singletons_preserve_every_other_byte(self):
        clause = b'PROPERTIES DrainTerminates CallerReturns'
        for name in c.REQUIRED_PROPERTIES:
            with self.subTest(property=name):
                projected = c.project_configuration(self.model,self.cfg,name)
                self.assertEqual(projected.replace(b'PROPERTIES '+name.encode(),clause),self.cfg)
                record=c.validate_projection(self.model,self.cfg,projected,name)
                self.assertEqual(record['scope'],'CFG_PROJECTION_BYTES_ONLY')

    def test_original_inputs_remain_unchanged(self):
        c.project_configuration(self.model,self.cfg,'DrainTerminates')
        self.assertEqual(hashlib.sha256(self.model).hexdigest(),c.ORIGINAL_MODEL_SHA256)
        self.assertEqual(hashlib.sha256(self.cfg).hexdigest(),c.ORIGINAL_CFG_SHA256)

    def test_changed_model_is_refused(self):
        with self.assertRaises(c.ContractError):c.project_configuration(self.model+b'\n',self.cfg,'DrainTerminates')

    def test_reduced_full_domain_is_refused(self):
        with self.assertRaises(c.ContractError):c.project_configuration(self.model,self.cfg.replace(b'Items = 5',b'Items = 1'),'DrainTerminates')

    def test_missing_invariant_is_refused(self):
        with self.assertRaises(c.ContractError):c.project_configuration(self.model,self.cfg.replace(b' RestartSound',b''),'DrainTerminates')

    def test_added_constraint_is_refused(self):
        with self.assertRaises(c.ContractError):c.project_configuration(self.model,self.cfg+b'CONSTRAINT FALSE\n','DrainTerminates')

    def test_unknown_or_multiple_property_selection_is_refused(self):
        for name in ('Other','DrainTerminates CallerReturns','drainterminates','DrainTerminates ',None,1):
            with self.subTest(name=name),self.assertRaises(c.ContractError):c.project_configuration(self.model,self.cfg,name)

    def test_mutable_original_buffers_are_refused(self):
        with self.assertRaises(c.ContractError):c.project_configuration(bytearray(self.model),self.cfg,'CallerReturns')

    def test_projected_constant_change_is_refused(self):
        p=c.project_configuration(self.model,self.cfg,'DrainTerminates').replace(b'Sources = 3',b'Sources = 1')
        with self.assertRaises(c.ContractError):c.validate_projection(self.model,self.cfg,p,'DrainTerminates')

    def test_projection_cannot_substitute_the_other_property(self):
        p=c.project_configuration(self.model,self.cfg,'CallerReturns')
        with self.assertRaises(c.ContractError):c.validate_projection(self.model,self.cfg,p,'DrainTerminates')

    def test_projection_cannot_append_an_override(self):
        p=c.project_configuration(self.model,self.cfg,'DrainTerminates')+b'INIT DifferentInit\n'
        with self.assertRaises(c.ContractError):c.validate_projection(self.model,self.cfg,p,'DrainTerminates')

    def test_original_two_property_cfg_is_not_a_singleton(self):
        with self.assertRaises(c.ContractError):c.validate_projection(self.model,self.cfg,self.cfg,'DrainTerminates')


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.binding='a'*64
        self.members=[dict(property=name,native_verified=True,binding_sha256=self.binding,
                           run_id='run-'+str(i),receipt_sha256=str(i+1)*64,
                           distinct_states=c.MINIMUM_DISTINCT)
                      for i,name in enumerate(c.REQUIRED_PROPERTIES)]

    def ok(self,members=None,binding=None):
        return c.normalized_pair_has_coverage(self.members if members is None else members,
                                              self.binding if binding is None else binding)

    def test_both_orders_cover_the_same_single_original_condition(self):
        self.assertTrue(self.ok())
        self.assertTrue(self.ok(list(reversed(self.members))))

    def test_property_coverage_is_exact(self):
        self.assertTrue(c.covers_all_properties(list(c.REQUIRED_PROPERTIES)))
        for names in ([],['DrainTerminates'],['CallerReturns'],['DrainTerminates']*2,
                      ['CallerReturns']*2,['Other','CallerReturns'],list(c.REQUIRED_PROPERTIES)+['Other']):
            with self.subTest(names=names):self.assertFalse(c.covers_all_properties(names))

    def test_untyped_property_inputs_are_refused(self):
        for names in (None,tuple(c.REQUIRED_PROPERTIES),'DrainTerminates', [True,'CallerReturns'],['DrainTerminates',None]):
            with self.subTest(names=names):self.assertFalse(c.covers_all_properties(names))

    def test_unknown_spelling_is_not_normalized_to_success(self):
        for name in ('drainterminates','DrainTerminates ','DrainTerminates\x00','\ud800'):
            with self.subTest(name=repr(name)):self.assertFalse(c.covers_all_properties([name,'CallerReturns']))

    def test_missing_or_extra_member_is_refused(self):
        for members in ([],self.members[:1],self.members+[self.members[0]]):self.assertFalse(self.ok(members))

    def test_repeated_property_is_refused_even_with_distinct_receipts(self):
        self.members[1]['property']='DrainTerminates'
        self.assertFalse(self.ok())

    def test_unfinished_second_member_is_refused(self):
        self.members[1]['native_verified']=False
        self.assertFalse(self.ok())

    def test_truthy_non_boolean_is_not_verification(self):
        for value in (1,'true',None):
            self.members[1]['native_verified']=value
            self.assertFalse(self.ok())

    def test_other_input_pair_cannot_be_borrowed(self):
        self.members[1]['binding_sha256']='b'*64
        self.assertFalse(self.ok())

    def test_noncanonical_expected_binding_is_refused(self):
        for value in ('A'*64,'a'*63,'g'*64,1):self.assertFalse(self.ok(binding=value))

    def test_duplicate_actual_run_is_refused(self):
        self.members[1]['run_id']=self.members[0]['run_id']
        self.assertFalse(self.ok())

    def test_duplicate_receipt_is_refused(self):
        self.members[1]['receipt_sha256']=self.members[0]['receipt_sha256']
        self.assertFalse(self.ok())

    def test_bad_receipt_hash_is_refused(self):
        for value in ('2'*63,'G'*64,True):
            self.members[1]['receipt_sha256']=value
            self.assertFalse(self.ok())

    def test_incomplete_state_search_cannot_use_large_other_count(self):
        self.members[1]['distinct_states']=c.MINIMUM_DISTINCT-1
        self.assertFalse(self.ok())

    def test_different_full_graph_counts_require_investigation(self):
        self.members[1]['distinct_states']=c.MINIMUM_DISTINCT+1
        self.assertFalse(self.ok())

    def test_boolean_or_float_state_count_is_refused(self):
        for value in (True,float(c.MINIMUM_DISTINCT),None):
            self.members[1]['distinct_states']=value
            self.assertFalse(self.ok())

    def test_missing_or_extra_normalized_field_is_refused(self):
        for change in ('missing','extra'):
            members=copy.deepcopy(self.members)
            if change=='missing':members[1].pop('native_verified')
            else:members[1]['silently_ignore_failure']=True
            self.assertFalse(self.ok(members))

    def test_empty_actual_run_identity_is_refused(self):
        self.members[1]['run_id']=''
        self.assertFalse(self.ok())

    def test_untyped_member_collection_is_refused(self):
        self.assertFalse(c.normalized_pair_has_coverage(tuple(self.members),self.binding))
        self.assertFalse(c.normalized_pair_has_coverage([None,self.members[1]],self.binding))


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();started=time.monotonic()
    suite=unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result=unittest.TextTestRunner(stream=sys.stdout,verbosity=2).run(suite)
    record=dict(status='TOOL_CONTRACT_TESTS_COMPLETE' if result.wasSuccessful() else 'TOOL_CONTRACT_TESTS_FAILED',
                scope='CFG_PROJECTION_AND_NORMALIZED_COVERAGE_ONLY',tests=result.testsRun,
                failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),
                elapsed_seconds=time.monotonic()-started,model_result='NOT_EVALUATED',
                original_full_cases_completed=0,
                source_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in (Path(__file__),Path(c.__file__))})
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:json.dump(record,stream,indent=2);stream.write('\n')
    print(json.dumps(record,ensure_ascii=True))
    raise SystemExit(0 if result.wasSuccessful() else 1)
