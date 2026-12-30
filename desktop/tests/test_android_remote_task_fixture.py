"""Host-side regression tests for real fixture command/parsing (not device evidence)."""
import unittest

from desktop.android_remote_task_fixture import CLASS, RUNNER, instrument_command, require_instrument_success


def result(method="prepareIdentity", finish=0, final=-1, marker=True, klass=CLASS):
    target=f"INSTRUMENTATION_STATUS: class={klass}\nINSTRUMENTATION_STATUS: test={method}\n"
    evidence="INSTRUMENTATION_STATUS: fixture_public=synthetic\nINSTRUMENTATION_STATUS_CODE: 2\n" if marker else ""
    return (target+"INSTRUMENTATION_STATUS_CODE: 1\n"+evidence+
            target+f"INSTRUMENTATION_STATUS_CODE: {finish}\n"+
            f"INSTRUMENTATION_CODE: {final}\n")


class AndroidRemoteTaskFixtureRunnerTest(unittest.TestCase):
    def test_exact_component_is_last_and_options_are_bounded(self):
        first=instrument_command("prepareIdentity")
        self.assertEqual(first,["shell","am","instrument","-w","-r",
                                "-e","personalAgentFixtureOnly","true","-e","remoteTaskFixtureOnly","true",
                                "-e","class",CLASS+"#prepareIdentity",RUNNER])
        second=instrument_command("submitAndReadOwnStatus",fixtureOffer="valid_abc-123",fixturePin="abc")
        self.assertEqual(second[-7:],["-e","fixtureOffer","valid_abc-123","-e","fixturePin","abc",RUNNER])
        with self.assertRaises(ValueError):
            instrument_command("other")
        with self.assertRaises(ValueError):
            instrument_command("submitAndReadOwnStatus",fixtureOffer="shell;bad")

    def test_raw_success_without_text_summary(self):
        require_instrument_success(result(),"prepareIdentity")

    def test_fail_closed_on_missing_target_skip_or_incomplete_evidence(self):
        for bad in [
            "Error: No instrumentation component supplied\nOK (1 test)\n",
            result(finish=-3), result(finish=-4), result(finish=-2),
            result(final=0), result(marker=False), result(klass="Other"),
            result(method="submitAndReadOwnStatus"), result()+"FAILURES!!!",
        ]:
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                require_instrument_success(bad,"prepareIdentity")

    def test_diagnostics_contain_no_device_payload(self):
        private="do-not-echo-offer-or-secret"
        with self.assertRaises(RuntimeError) as error:
            require_instrument_success(result(finish=-2)+"INSTRUMENTATION_STATUS: stack="+private,
                                       "prepareIdentity")
        self.assertNotIn(private,str(error.exception))
        self.assertIn("status_codes=[1, 2, -2]",str(error.exception))


if __name__=="__main__":
    unittest.main()
