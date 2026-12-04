"""The two permitted golden fixture items exercise shape scoring without adding a pack declaration."""
from kge.eval import shapescore
from tests.scratch import BUILD, profile_of


def test_shape_score_replays_two_existing_golden_items_without_live_observations(eng):
    prof = profile_of(BUILD)
    before = sorted(str(p) for p in prof.run_dir().glob('shadow/**/*') if p.is_file())
    assert shapescore.declared(eng) == []
    fixture = shapescore.ShapeTests('fixture-score', 'Fixture score', 'specify', 'fixture-score',
                                    None, True, 'pack', (('sage', 'v4', 'S06'), ('sage', 'v4', 'S07')), ())
    with eng.g.as_roles():
        row, = shapescore.score(eng, [fixture], prof.estate(), prof.asking())
    assert row['tests']['coded']['passed'] == row['tests']['coded']['of']
    assert row['tests']['coded']['of'] > 2
    assert row['agreement']['of'] + row['agreement']['unscored'] == row['tests']['coded']['of']
    assert all(0 <= side['wrong'] <= side['of'] for side in (row['tests']['coded'], row['tests']['graph']))
    assert sorted(str(p) for p in prof.run_dir().glob('shadow/**/*') if p.is_file()) == before
