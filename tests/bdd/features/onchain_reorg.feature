Feature: On-chain settlement reorg & RPC-fault resilience
  As an operator
  I want the watcher to survive a chain reorg and RPC faults
  So that settlement is re-confirmed without double-spend or drift

  Scenario: 3-block reorg is detected and rolled back
    Given an EVM RPC endpoint
    When three blocks are mined after a snapshot
    And a reorg reverts to the snapshot
    Then the orphaned blocks are gone and zero-sum holds

  Scenario: RPC fault is surfaced and the probe recovers
    Given an RPC endpoint that intermittently fails
    When the watcher probes the endpoint
    Then errors are counted and the probe recovers
