"""Wiring test: Proves EventBus actually delivers lifecycle events to consumers."""

import unittest
from grounded_kernel.events import EventBus, PreStepEvent, PreExecuteEvent, PostExecuteEvent, PostVerifyEvent
from grounded_kernel.responses import Response, Provenance


class TestEventBusDelivery(unittest.TestCase):
    def test_event_bus_delivery_to_registered_consumer(self):
        bus = EventBus()
        delivered_events = []

        def handle_pre_step(evt: PreStepEvent):
            delivered_events.append(evt)

        def handle_post_exec(evt: PostExecuteEvent):
            delivered_events.append(evt)

        # 1. Subscribe
        unsub_step = bus.subscribe(PreStepEvent, handle_pre_step)
        bus.subscribe(PostExecuteEvent, handle_post_exec)

        # 2. Emit PreStepEvent
        step_evt = PreStepEvent(turn=1, max_turns=5, state={"task": "wiring_check"})
        bus.emit(step_evt)

        self.assertEqual(len(delivered_events), 1)
        self.assertIsInstance(delivered_events[0], PreStepEvent)
        self.assertEqual(delivered_events[0].turn, 1)

        # 3. Emit PostExecuteEvent with dummy response
        resp = Response(
            verb="read",
            payload={"content": "test"},
            provenance=Provenance(commands=[], timestamp="2026-08-25T12:00:00Z", dbs={}, git_head="abc"),
            token_estimate=10,
            budget=400,
            truncated=False,
        )
        post_evt = PostExecuteEvent(tool_name="read", response=resp)
        bus.emit(post_evt)

        self.assertEqual(len(delivered_events), 2)
        self.assertIsInstance(delivered_events[1], PostExecuteEvent)
        self.assertEqual(delivered_events[1].tool_name, "read")

        # 4. Unsubscribe test
        unsub_step()
        bus.emit(PreStepEvent(turn=2, max_turns=5))
        self.assertEqual(len(delivered_events), 2)  # No new step event added


if __name__ == "__main__":
    unittest.main()
