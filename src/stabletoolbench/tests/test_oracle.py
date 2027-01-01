"""Offline reference-solution checks using isolated, synthetic observations."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1] / "src/stabletoolbench"
CLIPS = "get_channel_clips_for_kick_com_api_kick_api"
CHANNEL = "get_channel_details_for_kick_com_api_kick_api"
CATALOG = "api_all_for_movie_showtimes"
INFO = "api_information_for_movie_showtimes"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


oracle = load("oracle", PACKAGE / "task-template/solution/oracle.py")
with patch.dict(sys.modules, {"oracle": oracle}):
    extended = load("extended_oracle", PACKAGE / "extended_oracle.py")


def observation(value):
    return json.dumps({"error": "", "response": value})


def clip_plan(cursor):
    args = {"cursor": cursor, "channel_name": "gmhikaru"}
    return [{"name": CLIPS, "arguments": json.dumps(args)},
            {"name": CHANNEL, "arguments": '{"channel_name":"gmhikaru"}'}]


def ok(value):
    return {"code": 0, "observation": observation(value)}


class ClipTests(unittest.TestCase):
    def test_replays_and_adds_one_schema_valid_page(self):
        plan = clip_plan("")
        profile = {"category": {"name": "Chess"}, "users": [
            {"user": {"login": "streamer", "role": "host", "followers_count": 412}}]}
        data = [ok("Highlights"), ok(profile), ok('<a href="/clips/abc?x=1&amp;y=2">Endgame</a>')]
        with patch.object(oracle, "call", side_effect=data) as client:
            answer = oracle.reference_answer(plan)
        self.assertEqual(plan, clip_plan(""))
        self.assertEqual([call.args for call in client.call_args_list[:2]],
                         [(item["name"], item["arguments"]) for item in plan])
        self.assertEqual(client.call_count, 3)
        name, args = client.call_args.args
        self.assertEqual(name, CLIPS)
        self.assertEqual(json.loads(args), {"channel_name": "gmhikaru", "cursor": "0"})
        for text in ("Highlights", "Endgame", "/clips/abc?x=1&y=2", "Chess", "streamer", "412"):
            self.assertIn(text, answer)

    def test_no_repeat_when_already_on_first_page(self):
        with patch.object(oracle, "call", side_effect=[ok([]), ok({"name":"streamer"})]) as client:
            answer = oracle.reference_answer(clip_plan("0"))
        self.assertEqual(client.call_count, 2)
        self.assertIn("no entries", answer)

    def test_truncated_html_keeps_only_complete_links(self):
        payload = '<video src="https://example.org/clip1"></video><a href="https://example.org/unfinished'
        clipped = observation(payload)[:-2] + "..."
        answer = oracle.describe(clipped)
        self.assertIn("https://example.org/clip1", answer)
        self.assertNotIn("unfinished", answer)

    def test_transport_error_still_fails(self):
        with patch.object(oracle, "call", return_value={"code": 12}), self.assertRaises(RuntimeError):
            oracle.reference_answer(clip_plan(""))


class CinemaTests(unittest.TestCase):
    def test_catalog_limit_and_simulated_times(self):
        catalog = (CATALOG, observation("Get the list of sessions"))
        record = {"movie_id": "tt6105098", "title": "Test Movie", "showtimes": [
            {"date":"2023-09-01","theaters":[
                {"name":"A","address":"Main Street","schedule":[{"time":"18:00"},{"time":"20:00"}]},
                {"name":"B","schedule":[{"time":"19:00"}]}]}]}
        answer = extended.cinema_answer([catalog, catalog, (INFO, observation(json.dumps(record)))])
        self.assertIn("could not identify individual showtimes", answer)
        self.assertEqual(answer.count("Get the list of sessions"), 1)
        self.assertIn("2023-09-01 | A, Main Street | 18:00, 20:00", answer)
        self.assertIn("2023-09-01 | B | 19:00", answer)
        self.assertIn("simulated lookup associate with tt6105098? Test Movie", answer)
        self.assertNotIn("director", answer)

    def test_distinct_listings_and_wrong_id(self):
        records = [(CATALOG, observation("A at 18:30")), (CATALOG, observation("B at 20:00")),
                   (INFO, observation({"movie_id":"tt00", "title":"Another movie"}))]
        answer = extended.cinema_answer(records)
        self.assertNotIn("could not identify", answer)
        self.assertIn("A at 18:30", answer)
        self.assertIn("B at 20:00", answer)
        self.assertNotIn("Trivia", answer)

    def test_partial_json_never_completes_or_guesses_a_field(self):
        row = {"movie_id": "tt6105098", "title": 'A, "B"', "showtimes": [
            {"date": "2024-01-01", "theaters": [
                {"name":"C","schedule":[{"time":"15:00"},{"time":"17:30"}]}]}]}
        for value in (row, json.dumps(row)):
            raw = observation(value)
            clipped = raw[:raw.index("17:30")+2] + "..."
            answer = extended.cinema_answer([(INFO, clipped)])
            self.assertIn('A, "B"', answer)
            self.assertIn("2024-01-01 | C | 15:00", answer)
            self.assertNotIn("17", answer)
            self.assertIn("observation limit", answer)

    def test_no_extrapolation_from_incomplete_number(self):
        self.assertEqual(oracle.visible_json('{"title":"T","year":202...'), {"title":"T"})


with patch.dict(sys.modules, {"oracle": oracle}):
    nutrition = load("nutrition_oracle", PACKAGE / "nutrition_oracle.py")


class RecipeTests(unittest.TestCase):
    query = "2 pounds of chicken, 1 cup of rice, 3 tablespoons of olive oil"
    plan = [{"name": "v1_nutrition_for_nutrition_by_api_ninjas",
             "arguments": json.dumps({"query": query})}]

    def test_complete_response_uses_only_published_call(self):
        with patch.object(nutrition, "call", return_value=ok([{"name": "rice", "calories": 5}])) as run:
            answer = nutrition.report(self.plan)
        run.assert_called_once_with(self.plan[0]["name"], self.plan[0]["arguments"])
        self.assertIn("rice", answer)
        self.assertIn("calories: 5", answer)

    def test_truncation_recovers_each_quantity_separately(self):
        lookups = []
        def simulate(name, arguments):
            q = json.loads(arguments)["query"]
            lookups.append(q)
            if q == self.query:
                return {"code": 0, "observation": '{"error": "", "response": [{"name": "chicken"},...'}
            return ok({"name": q, "amount": 1})
        with patch.object(nutrition, "call", side_effect=simulate):
            answer = nutrition.report(self.plan)
        self.assertEqual(lookups, [self.query, *self.query.split(", ")])
        for ingredient in self.query.split(", "):
            self.assertIn(ingredient, answer)

    def test_broker_error_cannot_be_used_as_answer(self):
        with patch.object(nutrition, "call", return_value={"code": 1}):
            with self.assertRaises(RuntimeError):
                nutrition.report(self.plan)
