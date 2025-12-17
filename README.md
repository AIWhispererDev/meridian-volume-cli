# Meridian Swap

Automated USDT↔USDC swap on Movement Mainnet using Meridian DEX.

> ⚠️ **DISCLAIMER:** This tool is for educational and experimental purposes only. Always DYOR (Do Your Own Research). Use at your own risk. Never invest more than you can afford to lose. The authors are not responsible for any financial losses.

## Quick Start (1-Click Setup)

```bash
# Clone the repository
git clone https://github.com/AIWhispererDev/meridian-volume-cli.git
cd meridian-volume-cli

# Run as Administrator first:
choco install make

# Then run setup:
make setup
```

> **Note:** `choco install make` requires an Administrator PowerShell/CMD window. Right-click your terminal and select "Run as Administrator".

This installs dependencies and creates your `.env` file. Then:

1. Edit `.env` and add your private key
2. Run: `make run`

---

## Manual Setup

### Step 1: Install Python

If you don't have Python installed:
1. Go to https://www.python.org/downloads/
2. Download Python 3.10 or newer
3. Run installer, check "Add Python to PATH"
4. Restart your terminal

Verify:
```bash
python --version
```

### Step 2: Install Dependencies

```bash
make install
```

Or manually:
```bash
pip install -r requirements.txt
```

### Step 3: Configure Private Key

```bash
make env
```

This creates `.env` from the template. Open it and add your key:

```
MOVEMENT_PRIVATE_KEY=ed25519-priv-0xYOUR_PRIVATE_KEY_HERE
```

**Getting your key:**
Settings → Security → Show Private Key

The `ed25519-priv-` prefix is required (AIP-80 format). If your key starts with just `0x`, add `ed25519-priv-` before it.

### Step 4: Fund Your Wallet

Your wallet needs:
- **USDT.e and/or USDC.e** - tokens to swap
- **MOVE** - for gas (~0.005 MOVE per swap)

### Step 5: Run

```bash
make run
```

Or with custom settings:
```bash
python meridian_swap.py --amount 5 --volume 100
```

This will:
- Do $5 swaps
- Keep swapping until $100 total volume
- Alternate between USDT→USDC and USDC→USDT

---

## Command Options

| Option | Default | Description |
|--------|---------|-------------|
| `--amount` | 5 | Dollar amount per swap |
| `--volume` | 100 | Target total volume |
| `--slippage` | 0.5 | Slippage tolerance % |
| `--delay` | 2 | Seconds between swaps |

## Examples

```bash
# Small swaps for testing
python meridian_swap.py --amount 1 --volume 10

# Standard
python meridian_swap.py --amount 5 --volume 100

# Larger volume
python meridian_swap.py --amount 50 --volume 10000

# Faster execution
python meridian_swap.py --amount 10 --volume 500 --delay 1

# Higher slippage for volatile markets
python meridian_swap.py --amount 5 --volume 100 --slippage 1.0
```

---

## What the Script Does

1. Connects to Movement Mainnet RPC
2. Checks your USDT and USDC balances
3. If needed, consolidates small balances into one token
4. Swaps back and forth: USDT→USDC→USDT→USDC...
5. Tracks volume until target reached
6. Retries failed transactions (up to 3 times each)
7. Stops after 5 consecutive failures

---

## Troubleshooting

**"Set MOVEMENT_PRIVATE_KEY"**
- Create `.env` file with your key
- Make sure the file is in the same folder as the script

**"pip install" errors**
- Make sure Python is installed and in PATH
- Try `python -m pip install aptos-sdk httpx python-dotenv`

**"Need at least $X total"**
- Your wallet doesn't have enough USDT/USDC
- Bridge or transfer more tokens

**"5 consecutive failures"**
- Network might be congested
- Try increasing `--slippage` to 1.0 or higher
- Wait and try again later

**AIP-80 warning**
- Add `ed25519-priv-` prefix to your key in `.env`

---

## Technical Details

### Network
- **Chain**: Movement Mainnet (Aptos-compatible L2)
- **RPC**: `https://mainnet.movementnetwork.xyz/v1`

### Contract Addresses
| Contract | Address |
|----------|---------|
| Meridian Router | `0xc36ceb6d7b137cea4897d4bc82d8e4d8be5f964c4217dbc96b0ba03cc64070f4` |
| USDT.e | `0x447721a30109c662dde9c73a0c2c9c9c459fb5e5a9c92f03c50fa69737f5d08d` |
| USDC.e | `0x83121c9f9b0527d1f056e21a950d6bf3b9e9e2e8353d0e95ccea726713cbea39` |
| USDT/USDC Pool | `0x78f3de4897720dbf03ada5c018c35a5ea41f9351bb5a80405091d18bb4fe7d1a` |

### Router Function
```move
public entry fun swap_exact_in_router_entry<T>(
    sender: &signer,
    pools: vector<Object<Pool>>,
    path: vector<Object<Metadata>>,
    amount_in: u64,
    final_metadata_out: Object<Metadata>,
    min_amount_out: u64
)
```

### Gas Costs
- Typical: ~0.002-0.005 MOVE per swap
- Maximum: ~0.01 MOVE per swap
- 100 swaps ≈ 0.2-0.5 MOVE total

### Token Decimals
Both USDT.e and USDC.e use 6 decimals:
- $1.00 = 1,000,000 raw units
- $0.01 = 10,000 raw units

### Transaction Flow
1. Query balances via View function
2. Build EntryFunction payload with BCS-encoded args
3. Sign with Ed25519 (aptos-sdk)
4. Submit BCS transaction to RPC
5. Poll for confirmation

---

## Security & Safety

⚠️ **Important Safety Tips:**

- **Never share your private key** with anyone
- **Use a dedicated wallet** - don't use your main wallet with large holdings
- **Start small** - test with small amounts first before scaling up
- **Add `.env` to your `.gitignore`** - never commit your private key
- **Understand the risks** - DeFi involves smart contract risk, slippage, and potential losses
- **Monitor your transactions** - check the explorer to verify swaps are working correctly
- Private key is only read from `MOVEMENT_PRIVATE_KEY` environment variable and never leaves your machine

🛡️ **Best Practices:**
- Keep your main funds in a separate hardware wallet
- Only deposit what you're willing to risk into the bot wallet
- Regularly withdraw profits to a secure wallet

---

## Any Token Swap (meridian_swap_any.py)

An extended version that supports swapping any token pair available on Meridian DEX.

### Features

- Swap any token pair (not just USDT/USDC)
- List all available tokens and pools
- Auto-detect best pool for volume
- Shows pool TVL and type (stable, v2, metastable)

### Usage

```bash
# Default pair (USDT.e/USDC.e) - same as original script
python meridian_swap_any.py --amount 50 --volume 10000

# Swap different tokens
python meridian_swap_any.py -a USDa -b sUSDa --amount 50 --volume 10000
python meridian_swap_any.py -a MOVE -b USDC.e --amount 10 --volume 500

# Auto-detect best pool (scans all pools, slower startup)
python meridian_swap_any.py --auto --amount 50 --volume 10000

# List available tokens
python meridian_swap_any.py --list

# List pools with TVL (>$50k by default)
python meridian_swap_any.py --pools
python meridian_swap_any.py --pools --min-tvl 10000
```

### Command Options

| Option | Default | Description |
|--------|---------|-------------|
| `-a, --token-a` | USDT.e | First token symbol |
| `-b, --token-b` | USDC.e | Second token symbol |
| `--amount` | 5 | Dollar amount per swap |
| `--volume` | 100 | Target total volume |
| `--slippage` | 0.5 | Slippage tolerance % |
| `--delay` | 2 | Seconds between swaps |
| `--auto` | - | Auto-detect best pool |
| `--list` | - | List available tokens |
| `--pools` | - | List pools with TVL |
| `--min-tvl` | 50000 | Min TVL filter for --pools |

### Available High-TVL Pools (>$50k)

| Pair | Type | TVL |
|------|------|-----|
| USDa / sUSDa | metastable | ~$5.6M |
| USDT.e / USDC.e | stable | ~$1.9M |
| MOVE / TT | v2 | ~$1.2M |
| MOVE / USDC.e | v2 | ~$845k |
| USDC.e / USDe | stable | ~$796k |
| sUSDe / USDC.e | metastable | ~$746k |
| USDT.e / USDa | stable | ~$683k |
| ARAP / USDT.e | v2 | ~$481k |
| MOVE / CAPY | v2 | ~$267k |

### Pool Types

- **stable**: Low fee (1 bps), optimized for stablecoin pairs
- **metastable**: For pegged assets with slight price variations
- **v2**: Standard AMM pools (30 bps fee)
