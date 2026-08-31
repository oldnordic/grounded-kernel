import unittest
from grounded_kernel.evolution.learning_log import ParetoTracker, CandidateEvaluation

class TestOpenEvolvePareto(unittest.TestCase):
    def setUp(self):
        self.tracker = ParetoTracker()

    def test_pareto_dominance(self):
        # Candidate 1: baseline
        cand1 = CandidateEvaluation(
            candidate_id="c1",
            speedup=1.0,
            memory_mb=100.0,
            lines_deleted=0
        )
        # Candidate 2: faster and less memory -> dominates c1
        cand2 = CandidateEvaluation(
            candidate_id="c2",
            speedup=1.5,
            memory_mb=80.0,
            lines_deleted=5
        )
        # Candidate 3: faster but uses more memory -> Pareto frontier with c2
        cand3 = CandidateEvaluation(
            candidate_id="c3",
            speedup=2.0,
            memory_mb=120.0,
            lines_deleted=2
        )

        self.assertTrue(cand2.dominates(cand1))
        self.assertFalse(cand1.dominates(cand2))
        self.assertFalse(cand2.dominates(cand3))
        self.assertFalse(cand3.dominates(cand2))

    def test_frontier_update(self):
        c1 = CandidateEvaluation(candidate_id="c1", speedup=1.0, memory_mb=100.0, lines_deleted=0)
        c2 = CandidateEvaluation(candidate_id="c2", speedup=1.5, memory_mb=80.0, lines_deleted=5)
        
        self.tracker.add_candidate(c1)
        self.assertEqual(len(self.tracker.get_pareto_frontier()), 1)

        self.tracker.add_candidate(c2)
        frontier = self.tracker.get_pareto_frontier()
        self.assertEqual(len(frontier), 1)
        self.assertEqual(frontier[0].candidate_id, "c2")

if __name__ == "__main__":
    unittest.main()
