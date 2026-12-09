# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp(prefix="pulse-test-"))
os.environ.setdefault("PULSE_PORT", "5999")
for name in ("GROQ_API_KEY", "TMDB_API_KEY", "YOUTUBE_API_KEY"):
    os.environ.pop(name, None)

from pulseos import content, smart  # noqa: E402


class Classifier(unittest.TestCase):
    DESCRIPTIONS = ["a good under 18 family friendly movie", "search for horror movies", "something funny", "movies like inception",
                    "best sci-fi series", "I want a good family movie for kids", "good romantic comedies from 2019",
                    "a horror movie", "kids movies", "movies with tom hanks", "suggest me a movie", "what should i watch",
                    "can you find a nice animated film for my kids to watch tonight", "a good comedy"]
    TITLES = ["interstellar", "the dark knight", "love", "oppenheimer", "spider-man no way home", "avengers endgame", "top gun maverick",
              "once upon a time in hollywood", "the girl with the dragon tattoo", "funny games", "the good the bad and the ugly",
              "best of enemies", "family guy", "the family man", "friendly fire", "good will hunting", "the horror"]

    def test_descriptions_are_recognised(self):
        for q in self.DESCRIPTIONS:
            self.assertTrue(smart.looks_descriptive(q), q)

    def test_titles_are_left_alone(self):
        for q in self.TITLES:
            self.assertFalse(smart.looks_descriptive(q), q)

    def test_filler_words_are_stripped_from_a_title(self):
        self.assertEqual(smart.clean_title("the movie interstellar"), "interstellar")
        self.assertEqual(smart.clean_title("coco film"), "coco")
        self.assertEqual(smart.clean_title("the dark knight"), "the dark knight")


class Reading(unittest.TestCase):
    def test_family_and_age_hints(self):
        w = smart.parse("a good under 18 family friendly movie")
        self.assertTrue(w["family"])
        self.assertEqual((w["genres"], w["kind"]), (["Family"], "movie"))

    def test_family_never_keeps_unsafe_genres(self):
        self.assertNotIn("Horror", smart.parse("a scary horror movie for kids")["genres"])

    def test_series_genre_and_year(self):
        w = smart.parse("best sci-fi series from 2019")
        self.assertEqual((w["kind"], w["genres"], w["year"]), ("series", ["Sci-Fi"], 2019))

    def test_json_is_found_inside_chatty_replies(self):
        self.assertEqual(smart.extract_json('Sure!\n```json\n{"a": [1, {"b": 2}]}\n```'), {"a": [1, {"b": 2}]})
        self.assertIsNone(smart.extract_json("no json here"))

    def test_title_matching_is_strict_enough_to_drop_wrong_results(self):
        found = [{"title": "Coco", "year": "2017"}, {"title": "Coco Chanel", "year": "2008"}]
        self.assertEqual(smart.best_match("Coco", 2017, found)["year"], "2017")
        self.assertIsNone(smart.best_match("Paddington", 2014, found))


class Discovering(unittest.TestCase):
    def movie(self, title, year="2017"):
        return {"id": f"imdb:movie:{title}", "title": title, "type": "movie", "year": year, "rating": "", "overview": "",
                "poster": "p", "backdrop": "", "providers": [], "links": []}

    def test_titles_from_the_model_are_checked_and_invented_ones_dropped(self):
        ask = mock.Mock(return_value='{"heading": "Family‑friendly picks", "kind": "movie", "titles": ['
                                     '{"title": "Coco", "year": 2017}, {"title": "A Film That Does Not Exist", "year": 2020}, '
                                     '{"title": "Moana", "year": 2016}]}')
        catalogue = {"Coco": [self.movie("Coco")], "Moana": [self.movie("Moana", "2016")], "A Film That Does Not Exist": []}
        with mock.patch.object(content, "search_titles", side_effect=lambda t: catalogue[t]):
            r = smart.discover("a good family movie", ask=ask)
        self.assertEqual([i["title"] for i in r["items"]], ["Coco", "Moana"])
        self.assertTrue(r["ai"])
        self.assertEqual(r["heading"], "Family-friendly picks")        # no odd hyphen characters
        self.assertIn("family friendly movies", r["say"])
        self.assertIn("Coco and Moana", r["say"])

    def test_without_ai_the_catalogue_is_used_and_unsafe_titles_are_kept_out(self):
        metas = {"metas": [
            {"id": "tt1", "type": "movie", "name": "Paddington", "poster": "p", "genres": ["Family", "Comedy"], "imdbRating": "7.2"},
            {"id": "tt2", "type": "movie", "name": "Scary Thing", "poster": "p", "genres": ["Family", "Horror"], "imdbRating": "9.0"},
            {"id": "tt3", "type": "movie", "name": "Coco", "poster": "p", "genres": ["Family", "Animation"], "imdbRating": "8.4"}]}
        with mock.patch.object(content, "fetch", return_value=metas):
            r = smart.discover("a good under 18 family friendly movie", ask=None)
        self.assertEqual([i["title"] for i in r["items"]], ["Coco", "Paddington"])     # best rated first, horror removed
        self.assertFalse(r["ai"])

    def test_a_failing_model_falls_back_instead_of_raising(self):
        with mock.patch.object(content, "fetch", return_value={"metas": []}):
            r = smart.discover("funny movies", ask=mock.Mock(side_effect=RuntimeError("down")))
        self.assertEqual(r["items"], [])


if __name__ == "__main__":
    unittest.main()
