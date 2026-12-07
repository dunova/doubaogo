import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
from keyboard_broker import UserLearner


def _hex(text: str) -> str:
    return text.encode('utf-8').hex() if text else '-'


class FakeEngine:
    def __init__(self, cands_by_pe=None):
        self.calls = []
        self.pe = ''
        self.cands_by_pe = cands_by_pe or {}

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
            cands = self.cands_by_pe.get(self.pe, [])
            commit = cands[idx] if 0 <= idx < len(cands) else ''
            self.pe = ''
            return {'result': 0, 'cursor': 0, 'selected': 0, 'has_next': 0,
                    'preedit': '', 'candidates': '', 'commit': commit}
        raise AssertionError(f'Unexpected command: {cmd}')


class UserLearnerTests(unittest.TestCase):
    def _make_learner(self, tmp: Path):
        return UserLearner(learning_path=tmp / 'user_learning.json', phrase_path=tmp / 'custom_phrase.txt')

    def test_key_down_sync_with_stale_electron_context_never_demotes(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'meiy': ['没有', '🈚️'], 'yinq': ['引擎', '引起']})
            lr.dispatch(f'C {_hex("到底用了")} - key_down_sync', eng)
            eng.set_composition('meiy', ['没有', '🈚️'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            # Electron SurroundingText lagged behind and still says "到底用了"
            lr.dispatch(f'C {_hex("到底用了")} - key_down_sync', eng)
            eng.set_composition('yinq', ['引擎', '引起'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            self.assertEqual(lr.data, {'boost': {}, 'demote': {}})

    def test_backspace_then_rephrase_different_pinyin_never_demotes(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'meiy': ['没有', '🈚️'], 'diaoyong': ['调用', '调勇']})
            lr.dispatch(f'C {_hex("到底")} - key_down_sync', eng)
            eng.set_composition('meiy', ['没有', '🈚️'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            # Delete "没有" completely back to "到底"
            lr.dispatch(f'C {_hex("到底没")} - backspace', eng)
            lr.dispatch(f'C {_hex("到底")} - backspace', eng)
            # Rephrase with different pinyin "diaoyong" -> "调用"
            lr.dispatch(f'C {_hex("到底")} - key_down_sync', eng)
            eng.set_composition('diaoyong', ['调用', '调勇'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            self.assertEqual(lr.data, {'boost': {}, 'demote': {}})

    def test_punctuation_commit_never_learns(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine()
            lr.dispatch(f'C {_hex("我打")} - key_down_sync', eng)
            eng.set_composition('meiy', ['没有', '🈚️'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)
            lr.dispatch(f'C {_hex("我打没")} - backspace', eng)
            lr.dispatch(f'C {_hex("我打")} - backspace', eng)
            # Punctuation commit does not match pinyin or word filter
            lr._on_commit('，', 'meiy', eng)
            self.assertEqual(lr.data, {'boost': {}, 'demote': {}})

    def test_same_pinyin_same_length_backspace_correction_learns(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'ma': ['嘛', '吗', '马']})
            lr.dispatch(f'C {_hex("问问题不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            lr.dispatch('P', eng)
            lr.dispatch('S 0', eng)  # committed '嘛'
            # User presses backspace removing '嘛'
            lr.dispatch(f'C {_hex("问问题不是")} - backspace', eng)
            # Re-types same pinyin 'ma' and picks '吗'
            lr.dispatch(f'C {_hex("问问题不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            lr.dispatch('P', eng)
            reply = lr.dispatch('S 1', eng)
            self.assertEqual(reply['commit'], '吗')
            self.assertEqual(lr.data['boost']['不是|ma']['吗'], 3)
            self.assertEqual(lr.data['demote']['不是|ma']['嘛'], 3)
            self.assertTrue(any(c.startswith('U ') for c in eng.calls))

            # Next time in same context, '吗' ranks ahead of '嘛'
            lr.dispatch(f'C {_hex("这不是")} - key_down_sync', eng)
            eng.set_composition('ma', ['嘛', '吗', '马'])
            ranked = [w for w in lr.dispatch('P', eng)['candidates'].splitlines() if w]
            self.assertEqual(ranked, ['吗', '马', '嘛'])

    def test_explicit_demote_hotkey_still_works(self):
        with tempfile.TemporaryDirectory() as td:
            lr = self._make_learner(Path(td))
            eng = FakeEngine({'meiy': ['🈚️', '没有']})
            lr.dispatch(f'C {_hex("还")} - key_down_sync', eng)
            eng.set_composition('meiy', ['🈚️', '没有'])
            lr.dispatch('P', eng)
            res = lr.dispatch('D 0', eng)
            ranked = [w for w in res['candidates'].splitlines() if w]
            self.assertEqual(ranked, ['没有', '🈚️'])
            self.assertEqual(lr.data['demote']['|meiy']['🈚️'], 5)


if __name__ == '__main__':
    unittest.main()
