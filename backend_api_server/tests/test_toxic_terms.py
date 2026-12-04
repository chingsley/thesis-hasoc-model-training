"""Tests for the leave-one-out ranking behind the "Most Toxic Terms" word cloud.

Run from backend_api_server/:

    ../kc_train_venv/bin/python -m unittest discover -s tests

No model is loaded: a stand-in scorer makes a text toxic when it contains a given word.
"""

import unittest
from unittest import mock

from app import analytics_service


def post(post_id, text, label="Hate", stored_normal=0.0):
    return {
        "id": post_id,
        "tweet": text,
        "predicted_label": label,
        "probabilities": {"normal": stored_normal, "abuse": 0.0, "hate": 1.0 - stored_normal},
    }


def scorer(toxic_words, calls=None):
    """P(Normal) is 0.2 when the text contains a toxic word, else 0.9."""

    def predict(texts):
        if calls is not None:
            calls.append(list(texts))
        results = []
        for text in texts:
            words = set(text.split())
            normal = 0.2 if words & set(toxic_words) else 0.9
            results.append({"probabilities": {"normal": normal, "abuse": 0.0, "hate": 1.0 - normal}})
        return results

    return predict


class ToxicTermsTests(unittest.TestCase):
    def setUp(self):
        analytics_service._toxic_terms_cache.clear()
        patcher = mock.patch.object(analytics_service, "effective_model_set", return_value="original")
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_terms(self, posts, predict):
        with mock.patch.object(analytics_service.user_posts_service, "list_org_posts", return_value=posts):
            return analytics_service.user_toxic_terms(predict, organization_id=1, language="igbo")

    def test_only_the_toxic_word_gets_credit(self):
        # The stored score (P(Normal) = 0.0) differs from the reduced post's score (0.2).
        # Measured against the stored score, every word would show a drop of 0.8 - 0.1;
        # measured against the reduced post, only the toxic word drops.
        posts = [post(1, "Ndi ofe mmanu, these people are SLUR!", stored_normal=0.0)]
        terms = self.run_terms(posts, scorer({"slur"}))
        self.assertEqual([row["text"] for row in terms], ["slur"])
        self.assertAlmostEqual(terms[0]["contribution"], 0.7)
        self.assertEqual(terms[0]["count"], 1)

    def test_baseline_is_the_reduced_post(self):
        calls = []
        posts = [post(1, "The slur against people here", stored_normal=0.5)]
        self.run_terms(posts, scorer({"slur"}, calls))
        scored = [text for batch in calls for text in batch]
        # "the" is a stopword and "against people here" remain: the reduced post is scored once.
        self.assertIn("slur against people here", scored)

    def test_candidates_follow_order_of_appearance(self):
        # 29 filler words that sort before "zebra" come after it in the post. Alphabetical
        # selection of the first 25 would never test "zebra".
        filler = " ".join("aaa{0:02d}".format(i) for i in range(29))
        posts = [post(1, "zebra " + filler)]
        terms = self.run_terms(posts, scorer({"zebra"}))
        self.assertEqual([row["text"] for row in terms], ["zebra"])

    def test_at_most_25_candidates_per_post(self):
        calls = []
        words = " ".join("word{0:02d}".format(i) for i in range(40))
        self.run_terms([post(1, words)], scorer(set(), calls))
        scored = [text for batch in calls for text in batch]
        # one baseline plus 25 leave-one-out texts
        self.assertEqual(len(scored), 26)

    def test_value_is_mean_drop_times_occurrences(self):
        posts = [post(1, "slur people"), post(2, "slur folks"), post(3, "calm people")]
        terms = self.run_terms(posts, scorer({"slur"}))
        self.assertEqual(terms[0]["text"], "slur")
        self.assertEqual(terms[0]["count"], 2)
        self.assertAlmostEqual(terms[0]["value"], 1.4)

    def test_normal_posts_are_ignored(self):
        posts = [post(1, "slur people", label="Normal")]
        self.assertEqual(self.run_terms(posts, scorer({"slur"})), [])

    def test_post_with_a_single_candidate_word_is_skipped(self):
        # Removing the only word would leave nothing to score.
        self.assertEqual(self.run_terms([post(1, "slur!!")], scorer({"slur"})), [])

    def test_short_words_and_stopwords_are_not_candidates(self):
        posts = [post(1, "the an slur people")]
        terms = self.run_terms(posts, scorer({"slur"}))
        self.assertEqual([row["text"] for row in terms], ["slur"])


if __name__ == "__main__":
    unittest.main()
