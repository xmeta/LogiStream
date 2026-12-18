# Synthetic handoff receipt and start evidence

This fixed single-handoff development fixture begins after synchronization.
The trusted caller supplies the current base/HEAD, packet SHA and assignee.
A receipt means the named reader compared bytes with that SHA; it is not
evidence that work began. One separate post-receipt start event counts as one
start. A missing receipt and a delayed receipt for the old HEAD both leave
one existing wait and zero starts. A repeated event opens no additional slot.

The model takes known event identities, sequences, and actor strings as inputs.
It does not authenticate people or evidence, transmit work, schedule or launch
agents, implement distribution or durable exclusion, or measure latency.
Run python -m unittest discover -s tests -t . -p test_handoff_ack_dev.py -v.
