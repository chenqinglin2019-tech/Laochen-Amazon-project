"""Title focus: 1-2 core keywords (精准属性精准词 of the main selling point) written intact into
every title, the top-ranked one included; specs only through the gate."""
import tempfile
import unittest
from pathlib import Path

from keyword_fixtures import keywords as k, write
from test_keyword_workflow import completed_run


def record(word, decision='eligible', role='identity', applies_to=('all',), origin='raw'):
    return {'keyword': word, 'normalized': k.norm(word), 'decision': decision, 'role': role,
            'applies_to': list(applies_to), 'origin': origin}


def words(*records):
    return {r['normalized']: r for r in records}


WORDS = words(record('bud vase'), record('flower vase', role='synonym'), record('swan bud vase', role='attribute'),
              record('swan flower vase', role='attribute'), record('small bud vase', role='attribute'),
              record('glass vase', role='attribute'), record('6 inch bud vase', role='attribute'),
              record('flower holder', decision='deferred'), record('swan tall bud vase', applies_to=('child-02',)))
PROFILE = {'site': 'US', 'listing_mode': 'single',
           'product_identity': {'canonical_name': 'Swan Glass Bud Vase', 'protected_terms': ['bud vase']},
           'facts': [{'fact_id': 'shape', 'status': 'confirmed', 'source_ref': 'photo 1'},
                     {'fact_id': 'gift', 'status': 'unknown', 'source_ref': 'not stated'}],
           'measurements': [{'measurement_id': 'height', 'display_text': '6 in'},
                            {'measurement_id': 'width', 'display_text': '3 in'},
                            {'measurement_id': 'weight', 'display_text': '0.4 lb'}]}
TITLE = 'Swan Bud Vase, Clear Glass Flower Vase for Shelf and Desk'


def plan(**changes):
    value = {'primary_attribute': {'terms': ['swan'], 'fact_ids': ['shape'], 'source': 'model', 'reason': '天鹅造型'},
             'product_name_terms': ['bud vase', 'flower vase'], 'core_keywords': ['swan bud vase'],
             'spec_policy': 'auto', 'title_specs': [], 'purchase_reason': '书架上的小摆件', 'reason': '搜索量最高'}
    value.update(changes)
    return {'title_keywords': {'high': [], 'relevant': []}, 'title_plan': value}


def codes(issues, severity=None):
    return sorted(i['code'] for i in issues if severity is None or i['severity'] == severity)


def check(title_plan, title=TITLE, highlight='Holds one stem; gift boxed', product_input=None,
          profile=PROFILE, listing=None, raw=None, by_word=WORDS):
    listing = listing or {'title': title, 'item_highlight': highlight}
    return k.check_title_plan(profile, by_word, title_plan, listing, product_input, raw)


def raw(*rows):
    return {'raw': {'keyword_data': [dict(zip(('keyword', 'searches', 'source_file_count'), row)) for row in rows]}}


class CorePlanTest(unittest.TestCase):
    def test_clean_title_passes(self):
        self.assertEqual(check(plan()), [])
        self.assertEqual(check(plan(core_keywords=['swan bud vase', 'swan flower vase']),
                               title='Swan Bud Vase, Swan Flower Vase for Shelf'), [])

    def test_plan_is_required_and_has_one_or_two_core_keywords(self):
        self.assertEqual(codes(check({'title_keywords': {}})), ['keyword_title_plan_missing'])
        self.assertIn('keyword_core_count', codes(check(plan(core_keywords=[]))))
        self.assertIn('keyword_core_count', codes(check(plan(core_keywords=['swan bud vase', 'swan flower vase', 'bud vase']))))
        self.assertIn('keyword_core_count', codes(check(plan(core_keywords=['swan bud vase', 'Swan Bud Vase']))))

    def test_big_and_generic_words_are_not_core_keywords(self):
        self.assertEqual(codes(check(plan(core_keywords=['bud vase']))), ['keyword_core_not_precise'])
        self.assertEqual(codes(check(plan(core_keywords=['small bud vase']), title='Small Bud Vase')), ['keyword_core_not_precise'])
        self.assertIn('keyword_core_quarantine', codes(check(plan(core_keywords=['flower holder']))))
        self.assertIn('keyword_core_scope', codes(check(plan(core_keywords=['swan tall bud vase']), title='Swan Tall Bud Vase')))

    def test_main_selling_point_must_be_backed_and_follow_the_user(self):
        missing = plan(); del missing['title_plan']['primary_attribute']
        self.assertIn('keyword_primary_attribute', codes(check(missing)))
        unknown = plan(primary_attribute={'terms': ['swan'], 'fact_ids': ['gift'], 'source': 'model', 'reason': 'r'})
        self.assertEqual(codes(check(unknown)), ['keyword_primary_attribute'])
        self.assertEqual(codes(check(plan(), product_input={'primary_selling_point': '天鹅造型'})), ['keyword_primary_attribute'])
        user = plan(primary_attribute={'terms': ['swan'], 'fact_ids': ['shape'], 'source': 'user', 'reason': '用户指定'})
        self.assertEqual(check(user, product_input={'primary_selling_point': '天鹅造型'}), [])

    def test_product_name_terms_must_be_product_names(self):
        self.assertIn('keyword_name_terms', codes(check(plan(product_name_terms=['glass vase']))))
        self.assertIn('keyword_name_terms', codes(check(plan(product_name_terms=[]))))

    def test_top_precise_keyword_by_searches_must_be_chosen(self):
        data = raw(('bud vase', 12000, None), ('swan bud vase', 500, None), ('swan flower vase', 900, None))
        issues = check(plan(), raw=data)
        self.assertEqual(codes(issues), ['keyword_core_not_top'])
        self.assertIn('swan flower vase', issues[0]['message'])
        self.assertEqual(check(plan(core_keywords=['swan flower vase']), title='Swan Flower Vase, Clear Glass Bud Vase', raw=data), [])

    def test_without_searches_the_most_related_products_wins(self):
        data = raw(('swan bud vase', 0, 2), ('swan flower vase', None, 4), ('bud vase', 0, 9))
        issues = check(plan(), raw=data)
        self.assertEqual(codes(issues), ['keyword_core_not_top'])
        self.assertIn('swan flower vase', issues[0]['message'])
        self.assertEqual(check(plan(core_keywords=['swan bud vase', 'swan flower vase']),
                               title='Swan Bud Vase, Swan Flower Vase for Shelf', raw=data), [])
        # One precise word with real searches beats any number of related products.
        data = raw(('swan bud vase', 30, 1), ('swan flower vase', 0, 9))
        self.assertEqual(check(plan(), raw=data), [])

    def test_supplement_word_only_when_the_library_has_no_precise_word(self):
        library = words(record('bud vase'), record('swan bud vase', origin='product'))
        issues = check(plan(product_name_terms=['bud vase']), raw=raw(('bud vase', 9000, None)), by_word=library)
        self.assertEqual(codes(issues, 'warning'), ['keyword_core_no_data'])
        self.assertEqual(codes(issues, 'error'), [])

    def test_core_keyword_missing_or_split_in_title_fails(self):
        self.assertEqual(codes(check(plan(), title='Swan Glass Bud Vase for Shelf')), ['keyword_core_not_in_title'])
        self.assertEqual(codes(check(plan(core_keywords=['swan bud vase', 'swan flower vase']))), ['keyword_core_not_in_title'])


class TitleSpecTest(unittest.TestCase):
    def test_unplanned_spec_in_title_fails_and_planned_spec_passes(self):
        title = 'Swan Bud Vase 6 in for Shelf'
        self.assertEqual(codes(check(plan(), title=title)), ['keyword_title_spec_unplanned'])
        searched = {'measurement_id': 'height', 'basis': 'searched', 'keywords': ['6 inch bud vase'], 'reason': '买家带着高度搜'}
        self.assertEqual(check(plan(title_specs=[searched]), title=title), [])
        self.assertIn('keyword_title_spec_basis', codes(check(plan(title_specs=[dict(searched, keywords=['flower holder'])]), title=title)))
        self.assertIn('keyword_title_spec_basis', codes(check(plan(title_specs=[dict(searched, keywords=[])]), title=title)))
        self.assertIn('keyword_title_specs_shape', codes(check(plan(title_specs=[dict(searched, measurement_id='nope')]), title=title)))

    def test_at_most_one_spec_besides_product_name_specs(self):
        specs = [{'measurement_id': 'height', 'basis': 'searched', 'keywords': ['6 inch bud vase'], 'reason': 'r'},
                 {'measurement_id': 'width', 'basis': 'searched', 'keywords': ['6 inch bud vase'], 'reason': 'r'}]
        self.assertIn('keyword_title_spec_count', codes(check(plan(title_specs=specs), title='Swan Bud Vase 6 in, 3 in Wide')))
        specs[1]['basis'] = 'identity'
        self.assertEqual(check(plan(title_specs=specs), title='Swan Bud Vase 6 in, 3 in Wide'), [])

    def test_user_choice_exclude_and_include(self):
        searched = {'measurement_id': 'height', 'basis': 'searched', 'keywords': ['6 inch bud vase'], 'reason': 'r'}
        excluded = {'title_spec': 'exclude'}
        self.assertIn('keyword_spec_policy', codes(check(plan(), product_input=excluded)))
        self.assertIn('keyword_title_spec_excluded', codes(check(plan(spec_policy='exclude', title_specs=[searched]),
                                                                title='Swan Bud Vase 6 in', product_input=excluded)))
        self.assertEqual(check(plan(spec_policy='exclude'), product_input=excluded), [])
        included = {'constraints': {'title_spec': 'include'}}
        self.assertIn('keyword_title_spec_include', codes(check(plan(spec_policy='include'), product_input=included)))
        self.assertEqual(check(plan(spec_policy='include', spec_note='资料里没有用户要的容量'), product_input=included), [])
        user = {'measurement_id': 'height', 'basis': 'user', 'reason': '用户要求标题写高度'}
        self.assertEqual(check(plan(spec_policy='include', title_specs=[user]), title='Swan Bud Vase 6 in', product_input=included), [])
        self.assertIn('keyword_title_spec_basis', codes(check(plan(title_specs=[user]), title='Swan Bud Vase 6 in')))

    def test_spec_heavy_highlight_is_a_warning(self):
        issues = check(plan(), highlight='6 in tall, 3 in wide and 0.4 lb, holds one stem')
        self.assertEqual(codes(issues, 'warning'), ['keyword_highlight_specs'])
        self.assertEqual(codes(issues, 'error'), [])
        self.assertEqual(check(plan(), highlight='Holds one stem, 6 in tall'), [])

    def test_family_child_variation_value_is_not_counted_but_core_is_required(self):
        profile = dict(PROFILE, listing_mode='family', measurements=[{'measurement_id': 'width', 'display_text': '3 in'}],
                       variants=[{'variant_id': 'child-01', 'attributes': {'size': {'measurement_id': 'h1'}},
                                  'measurements': [{'measurement_id': 'h1', 'display_text': '6 in'}]},
                                 {'variant_id': 'child-02', 'attributes': {'size': {'measurement_id': 'h2'}},
                                  'measurements': [{'measurement_id': 'h2', 'display_text': '8 in'}]}])
        listing = {'parent': {'title': 'Swan Bud Vase for Shelf', 'item_highlight': 'Holds one stem'},
                   'variants': [{'variant_id': 'child-01', 'title': 'Swan Bud Vase for Shelf, 6 in', 'item_highlight': 'x'},
                                {'variant_id': 'child-02', 'title': 'Swan Glass Vase for Shelf, 8 in', 'item_highlight': 'x'}]}
        issues = check(plan(), profile=profile, listing=listing)
        self.assertEqual([(i['code'], i['path']) for i in issues], [('keyword_core_not_in_title', 'variants.child-02.title')])
        listing['variants'][1]['title'] = 'Swan Bud Vase for Shelf, 8 in, 3 in Wide'
        issues = check(plan(), profile=profile, listing=listing)
        self.assertEqual([(i['code'], i['path']) for i in issues], [('keyword_title_spec_unplanned', 'variants.child-02.title')])


class RunCheckTest(unittest.TestCase):
    def test_run_check_reads_user_choices_and_fails_when_core_is_wrong(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            completed_run(run)
            self.assertEqual(k.check_run(run)['status'], 'passed')
            write(run, '00_product_input.json', {'title_spec': 'exclude'})
            self.assertIn('keyword_spec_policy', codes(k.check_run(run)['issues']))
            write(run, '00_product_input.json', {'title_spec': 'auto', 'primary_selling_point': '304 不锈钢'})
            self.assertIn('keyword_primary_attribute', codes(k.check_run(run)['issues']))
            write(run, '00_product_input.json', {'title_spec': 'auto'})
            title_keywords = k.read_json(run / '05_title_keywords.json')
            title_keywords['title_plan']['core_keywords'] = ['Pen Holder']
            write(run, '05_title_keywords.json', title_keywords)
            result = k.check_run(run)
            self.assertEqual(result['status'], 'failed')
            self.assertIn('keyword_core_not_precise', codes(result['issues']))


if __name__ == '__main__':
    unittest.main()
