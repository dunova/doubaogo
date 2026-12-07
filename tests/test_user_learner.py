import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
from keyboard_broker import UserLearner


def _hex(text: str) -> str:
    return text.encode('utf-8').hex() if text else '-'


class FakeEngine:
    def __init__(self, cands_by_pe=None, partial_on=None):
        self.calls = []
        self.pe = ''
        self.cands_by_pe = cands_by_pe or {}
        self.partial_on = set(partial_on or [])

    def set_composition(self, pe: str, cands):
        self.pe = pe
        self.cands_by_pe[pe] = list(cands)

    def __call__(self, cmd: str):
        self.calls.append(cmd)
        if cmd in ('F', 'R', 'I') or cmd.startswith('C ') or cmd.startswith('U '):
            return {'result': 1, 'cursor': 0, 'selected': 0, 'has_next': 0,
                    'preedit': '', 'candidates': '', 'commit': ''}
        if cmd == 'P':
            cands = self.cands_by_pe.get(self.pe, [])
            return {'result': 1, 'cursor': 0, 'selected': 0, 'has_next': 0,
                    'preedit': self.pe, 'candidates': '\n'.join(cands) + '\n', 'commit': ''}
        if cmd.startswith('S '):
            idx = int(cmd.split()[1])
            if self.pe in self.partial_on:
                rem = self.pe[len(self.pe) // 2:]
                self.pe = rem
                cands = self.cands_by_pe.get(rem, ['字'])
                return {'result': 1, 'cursor': len(rem), 'selected': 0, 'has_next': 0,
                        'preedit': rem, 'candidates': '\n'.join(cands) + '\n', 'commit': ''}
            cands = self.cands_by_pe.get(self.pe, [])
            commit = cands[idx] if 0 <= idx < len(cands) else ''
            self.pe = ''
            return {'result': 0, 'cursor': 0, 'selected': 0, 'has_next': 0,
                    'preedit': '', 'candidates': '', 'commit': commit}
        raise AssertionError(f'Unexpected command: {cmd}')


class UserLearnerV2Tests(unittest.TestCase):
    def _make_learner(self, tmp: Path):
        return UserLearner(learning_path=tmp / 'user_learning.json', phrase_path=tmp / 'custom_phrase.txt')

    def test_non_first_selection_promotes_in_context_without_disturbing_unrelated(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'ma': ['嘛', '吗', '马']})
            lr.dispatch(f'C {_hex("这不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            lr.dispatch('P', eng)
            res = lr.dispatch('S 1', eng)
            self.assertEqual(res['commit'], '吗')

            # Same context suffix ("这不是" / "而不是"): 1 hit promotes '吗' to #1 and preserves '嘛' at #2
            lr.dispatch(f'C {_hex("而不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            ranked_ctx = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertEqual(ranked_ctx[:2], ['吗', '嘛'])

            # Unrelated context ("你在干"): '嘛' stays #1 (soft global +0.6 * 0.45 = +0.27 < 0.35 anchor)
            lr.dispatch(f'C {_hex("你在干")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            ranked_other = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertEqual(ranked_other[0], '嘛')

    def test_multiple_global_hits_promote_globally(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'shux': ['数显', '属性', '书香']})
            for ctx in ('第一个', '第二个'):
                lr.dispatch(f'C {_hex(ctx)} - key_down_sync', eng)
                eng.set_composition('shux', ['数显', '属性', '书香'])
                lr.dispatch('P', eng)
                lr.dispatch('S 1', eng)
            # Brand-new unseen context promotes '属性' globally
            lr.dispatch(f'C {_hex("全新的")} - key_down_sync', eng)
            eng.set_composition('shux', ['数显', '属性', '书香'])
            ranked = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertEqual(ranked[0], '属性')

    def test_self_healing_reselection_recovers_demoted_word(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'ma': ['嘛', '吗', '马']})
            lr.dispatch(f'C {_hex("请问这")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            lr.dispatch('P', eng)
            demoted = [w for w in lr.dispatch('D 0', eng)['candidates'].splitlines() if w]
            self.assertEqual(demoted[-1], '嘛')

            # User later explicitly selects '嘛' (at bottom index 2) -> heals & restores it!
            lr.dispatch('S 2', eng)
            lr.dispatch(f'C {_hex("请问这")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            healed = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertEqual(healed[0], '嘛')

    def test_explicit_demote_hotkey_sinks_globally(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'meiy': ['🈚️', '没有', '美元']})
            lr.dispatch(f'C {_hex("还是")} - key_down_sync', eng)
            eng.set_composition('meiy', ['🈚️', '没有', '美元'])
            lr.dispatch('P', eng)
            res = lr.dispatch('D 0', eng)
            self.assertEqual([w for w in res['candidates'].splitlines() if w][-1], '🈚️')

            # Also sunk in completely unrelated context
            lr.dispatch(f'C {_hex("完全不同")} - key_down_sync', eng)
            eng.set_composition('meiy', ['🈚️', '没有', '美元'])
            ranked = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertEqual(ranked[-1], '🈚️')

    def test_multipart_partial_commit_never_poisons_tail_syllable(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'shiyongma': ['使用', '试用'], 'ma': ['嘛', '吗']}, partial_on={'shiyongma'})
            lr.dispatch(f'C {_hex("怎么")} - key_down_sync', eng)
            eng.set_composition('shiyongma', ['使用', '试用'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)  # partial commit leaving preedit 'ma'
            eng.set_composition('ma', ['嘛', '吗'])
            lr.dispatch('P', eng)
            res = lr.dispatch('S 1', eng)
            self.assertEqual(res['commit'], '吗')
            # Must not poison 'ma' because session_partial_commits > 0
            self.assertEqual(lr.data['ctx'], {})
            self.assertEqual(lr.data['glob'], {})

    def test_emoji_protection_keeps_chinese_word_above_emoji(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'meiy': ['没有', '🈚️', '美元']})
            lr.dispatch(f'C {_hex("口袋")} - key_down_sync', eng)
            eng.set_composition('meiy', ['没有', '🈚️', '美元'])
            lr.dispatch('P', eng)
            lr.dispatch('S 2', eng)  # pick '美元' -> soft attenuate '没有'
            lr.dispatch(f'C {_hex("口袋")} - key_down_sync', eng)
            eng.set_composition('meiy', ['没有', '🈚️', '美元'])
            ranked = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertLess(ranked.index('没有'), ranked.index('🈚️'))

    def test_exponential_decay_and_v1_migration_and_lru_prune(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'user_learning.json'
            p.write_text(json.dumps({
                'boost': {'不是|ma': {'吗': 3}, '|shux': {'属性': 2}},
                'demote': {'不是|ma': {'嘛': 3}},
            }), encoding='utf-8')
            lr = UserLearner(learning_path=p, phrase_path=Path(td) / 'phrases.txt')
            self.assertEqual(lr.data['version'], 2)
            self.assertGreater(lr.score('请问不是', 'ma', '吗'), lr.score('请问不是', 'ma', '嘛'))

            now = time.time()
            # 60 days later -> 0.25x weight
            fresh = lr.score('请问不是', 'ma', '吗', now=now)
            aged = lr.score('请问不是', 'ma', '吗', now=now + 60 * 86400.0)
            self.assertAlmostEqual(aged, fresh * 0.25, delta=0.05)

            # Near-zero expired entries get pruned cleanly on save()
            lr.data['ctx']['old|ab'] = {'啊': [0.1, 1, int(now - 90 * 86400.0)]}
            lr.save()
            self.assertNotIn('old|ab', lr.data['ctx'])

    def test_stale_electron_context_rephrase_and_punctuation_never_demote(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'meiy': ['没有', '🈚️'], 'yinq': ['引擎', '引起'], 'diaoyong': ['调用', '调勇']})
            lr.dispatch(f'C {_hex("到底用了")} - key_down_sync', eng)
            eng.set_composition('meiy', ['没有', '🈚️'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            # Stale Electron context on key_down_sync
            lr.dispatch(f'C {_hex("到底用了")} - key_down_sync', eng)
            eng.set_composition('yinq', ['引擎', '引起'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            # Backspace + different pinyin rephrase
            lr.dispatch(f'C {_hex("到底没")} - backspace', eng)
            lr.dispatch(f'C {_hex("到底")} - backspace', eng)
            lr.dispatch(f'C {_hex("到底")} - key_down_sync', eng)
            eng.set_composition('diaoyong', ['调用', '调勇'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            # Punctuation commit
            lr._on_commit('，', 'meiy', 0, '没有', '', eng)
            self.assertEqual(lr.data['ctx'], {})
            self.assertEqual(lr.data['glob'], {})

    def test_same_pinyin_same_length_backspace_correction_learns_and_uploads(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'ma': ['嘛', '吗', '马']})
            lr.dispatch(f'C {_hex("问问题不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            lr.dispatch(f'C {_hex("问问题不是")} - backspace', eng)
            lr.dispatch(f'C {_hex("问问题不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            lr.dispatch('P', eng)
            reply = lr.dispatch('S 1', eng)
            self.assertEqual(reply['commit'], '吗')
            self.assertTrue(any(c.startswith('U ') for c in eng.calls))
            lr.dispatch(f'C {_hex("这不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            ranked = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertEqual(ranked[0], '吗')
            self.assertGreater(ranked.index('嘛'), ranked.index('吗'))


if __name__ == '__main__':
    unittest.main()
