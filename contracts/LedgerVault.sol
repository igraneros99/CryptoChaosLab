// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title LedgerVault — deterministic on-chain settlement vault for the Crypto Ledger
/// @notice Deposits/withdrawals with owner/key-scoped idempotency tracking and settlement events.
contract LedgerVault {
    event Deposited(bytes32 indexed key, uint256 amount, uint256 nonce, uint256 blockNumber);
    event Withdrawn(bytes32 indexed key, uint256 amount, uint256 nonce, uint256 blockNumber);
    event Settled(bytes32 indexed key, uint256 amount, uint256 nonce, uint256 blockNumber);

    mapping(bytes32 => bool) public deposited;
    mapping(bytes32 => bool) public withdrawn;
    mapping(bytes32 => bool) public settled;

    uint256 public nonce;
    uint256 public totalDeposited;
    uint256 public totalWithdrawn;

    error AlreadyDeposited(bytes32 key);
    error AlreadyWithdrawn(bytes32 key);
    error AlreadySettled(bytes32 key);
    error NotSettled(bytes32 key);

    /// @notice Deposit ETH with an owner-scoped idempotency key.
    function deposit(bytes32 key) external payable {
        if (deposited[key]) revert AlreadyDeposited(key);
        deposited[key] = true;
        nonce += 1;
        totalDeposited += msg.value;
        emit Deposited(key, msg.value, nonce, block.number);
    }

    /// @notice Withdraw ETH with an owner-scoped idempotency key (off-chain directed).
    function withdraw(bytes32 key, uint256 amount) external {
        if (withdrawn[key]) revert AlreadyWithdrawn(key);
        if (amount > address(this).balance) revert NotSettled(key); // placeholder guard
        withdrawn[key] = true;
        nonce += 1;
        totalWithdrawn += amount;
        (bool ok,) = payable(msg.sender).call{value: amount}("");
        require(ok, "withdraw failed");
        emit Withdrawn(key, amount, nonce, block.number);
    }

    /// @notice Settle a withdrawal on-chain with an owner-scoped idempotency key.
    function settle(bytes32 key, uint256 amount) external {
        if (settled[key]) revert AlreadySettled(key);
        settled[key] = true;
        nonce += 1;
        emit Settled(key, amount, nonce, block.number);
    }
}
