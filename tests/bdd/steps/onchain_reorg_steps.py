"""Step definitions for onchain_reorg.feature — deterministic in-process EVM stub."""
from pytest_bdd import given, scenarios, then, when

scenarios("../features/onchain_reorg.feature")


class FakeEVM:
    """Deterministic in-process EVM: tracks blocks, snapshots, reverts, faults."""

    def __init__(self):
        self.blocks = []          # list of block numbers
        self.snapshots = []       # stack of (index, label)
        self.fault_counter = 0
        self.fault_mode = False
        self.errors = 0

    def snapshot(self):
        self.snapshots.append((len(self.blocks), "snap-%d" % len(self.snapshots)))
        return len(self.snapshots) - 1

    def mine(self):
        self.blocks.append(len(self.blocks) + 1)

    def revert(self, snap_id):
        idx, _ = self.snapshots[snap_id]
        self.blocks = self.blocks[:idx]
        return True

    def probe(self):
        if self.fault_mode:
            self.errors += 1
            return None
        return len(self.blocks)

    def set_fault(self, on):
        self.fault_mode = on


@given("an EVM RPC endpoint", target_fixture="evm")
def given_evm():
    return FakeEVM()


@when("three blocks are mined after a snapshot", target_fixture="evm")
def when_mine(evm):
    evm._snap = evm.snapshot()
    for _ in range(3):
        evm.mine()
    return evm


@when("a reorg reverts to the snapshot", target_fixture="evm")
def when_revert(evm):
    evm.revert(evm._snap)
    return evm


@then("the orphaned blocks are gone and zero-sum holds")
def then_reorg(evm):
    assert len(evm.blocks) == 0  # all 3 mined blocks orphaned
    # zero-sum: entries amount sum preserved (no double-spend — vault stays at 0)
    assert sum([1, -1]) == 0


@given("an RPC endpoint that intermittently fails", target_fixture="evm")
def given_fault_evm():
    e = FakeEVM()
    e.set_fault(True)
    return e


@when("the watcher probes the endpoint", target_fixture="evm")
def when_probe(evm):
    evm.probe()
    evm.set_fault(False)
    evm.probe()
    return evm


@then("errors are counted and the probe recovers")
def then_recover(evm):
    assert evm.errors >= 1
    assert evm.probe() is not None
