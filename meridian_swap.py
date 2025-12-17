"""
Meridian Volume - USDT↔USDC swaps on Movement Mainnet
"""
import argparse
import asyncio
import math
import os
import re

import httpx
from dotenv import load_dotenv

load_dotenv()

try:
    from aptos_sdk.account import Account
    from aptos_sdk.async_client import RestClient
    from aptos_sdk.transactions import EntryFunction, TransactionPayload, ModuleId
    from aptos_sdk.type_tag import TypeTag, StructTag
    from aptos_sdk.account_address import AccountAddress
except ImportError:
    print("pip install aptos-sdk")
    exit(1)

RPC = "https://mainnet.movementnetwork.xyz/v1"
ROUTER = "0xc36ceb6d7b137cea4897d4bc82d8e4d8be5f964c4217dbc96b0ba03cc64070f4"
TOKENS = {
    "USDC": "0x83121c9f9b0527d1f056e21a950d6bf3b9e9e2e8353d0e95ccea726713cbea39",
    "USDT": "0x447721a30109c662dde9c73a0c2c9c9c459fb5e5a9c92f03c50fa69737f5d08d",
}
POOL = "0x78f3de4897720dbf03ada5c018c35a5ea41f9351bb5a80405091d18bb4fe7d1a"

def validate_addr(a: str) -> bool:
    """Validate hex address format"""
    return bool(a and re.match(r'^0x[a-fA-F0-9]{1,64}$', a))

def norm(a): 
    if not validate_addr(a):
        raise ValueError(f"Invalid address format: {a}")
    return "0x" + a.replace("0x", "").lower().zfill(64)

def enc_u64(v): return v.to_bytes(8, "little")
def enc_addr(a): 
    if not validate_addr(a):
        raise ValueError(f"Invalid address format: {a}")
    return bytes.fromhex(a.replace("0x", "").zfill(64))
def enc_vec(addrs):
    n = len(addrs)
    r = bytes([n]) if n < 128 else bytes([(n & 0x7F) | 0x80, n >> 7])
    for a in addrs: r += enc_addr(a)
    return r

async def get_balance(addr: str, token: str) -> float:
    """Get balance using view function"""
    token_addr = TOKENS[token]
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(f"{RPC}/view", json={
            "function": "0x1::primary_fungible_store::balance",
            "type_arguments": ["0x1::fungible_asset::Metadata"],
            "arguments": [addr, token_addr]
        })
        if r.status_code == 200:
            data = r.json()
            if data and len(data) > 0:
                return int(data[0]) / 1_000_000
    return 0.0

async def do_swap(client, account, tin: str, tout: str, amt: int, slippage: float, retries: int = 3):
    tin_addr, tout_addr = norm(TOKENS[tin]), norm(TOKENS[tout])
    pool_addr, router = norm(POOL), norm(ROUTER)
    minout = int(amt * (100 - slippage) / 100)
    args = [enc_vec([pool_addr]), enc_vec([tout_addr]), enc_u64(amt), enc_addr(tin_addr), enc_u64(minout)]
    router_addr = AccountAddress.from_str(router)
    payload = EntryFunction(
        module=ModuleId(router_addr, "router"),
        function="swap_exact_in_router_entry",
        ty_args=[TypeTag(StructTag.from_str("0x1::string::String"))],
        args=args,
    )
    
    last_err = None
    for attempt in range(retries):
        try:
            signed = await client.create_bcs_signed_transaction(account, TransactionPayload(payload))
            tx = await client.submit_bcs_transaction(signed)
            await client.wait_for_transaction(tx)
            data = await client.transaction_by_hash(tx)
            if data.get("success"):
                return True, tx
            else:
                return False, data.get("vm_status", "Unknown error")
        except Exception as e:
            last_err = str(e)
            if attempt < retries - 1:
                await asyncio.sleep(1 + attempt)  # Backoff
            continue
    return False, last_err

async def farm(pk: str, amt: float, vol: float, slip: float, delay: float):
    account = Account.load_key(pk)
    addr = str(account.address())
    
    usdt = await get_balance(addr, "USDT")
    usdc = await get_balance(addr, "USDC")
    
    total = usdt + usdc
    min_swap = min(amt, vol)
    est_swaps = math.ceil(vol / amt)
    
    print(f"\nMeridian Volume Farm | ${amt} x ~{est_swaps} swaps = ${vol}")
    print(f"Wallet: {addr[:10]}...{addr[-6:]}")
    print(f"Balance: {usdt:.2f} USDT | {usdc:.2f} USDC")
    
    if total < min_swap:
        print(f"\n✗ Need at least ${min_swap} total (USDT+USDC)!")
        return
    
    client = RestClient(RPC)
    done, failed, volume = 0, 0, 0.0
    
    # Consolidate if needed: swap smaller balance into larger
    if usdt < min_swap and usdc < min_swap:
        if usdt < usdc:
            # Swap USDT into USDC (USDT is smaller)
            swap_raw = int(usdt * 0.99 * 1_000_000)
            print(f"Consolidating USDT→USDC ${usdt:.2f}...", end="", flush=True)
            try:
                ok, _ = await do_swap(client, account, "USDT", "USDC", swap_raw, slip)
                print(" ✓" if ok else " ✗")
            except Exception:
                print(" ✗")
        else:
            # Swap USDC into USDT (USDC is smaller)
            swap_raw = int(usdc * 0.99 * 1_000_000)
            print(f"Consolidating USDC→USDT ${usdc:.2f}...", end="", flush=True)
            try:
                ok, _ = await do_swap(client, account, "USDC", "USDT", swap_raw, slip)
                print(" ✓" if ok else " ✗")
            except Exception:
                print(" ✗")
        usdt = await get_balance(addr, "USDT")
        usdc = await get_balance(addr, "USDC")
        print(f"Balance: {usdt:.2f} USDT | {usdc:.2f} USDC")
    
    print()
    swap_num = 0
    consecutive_fails = 0
    max_consecutive_fails = 5
    min_balance = 1.0  # Stop if balance drops below $1
    
    while volume < vol:
        swap_num += 1
        
        # Check balances
        usdt = await get_balance(addr, "USDT")
        usdc = await get_balance(addr, "USDC")
        total = usdt + usdc
        
        # If total too low, stop
        if total < min_balance:
            print(f"\n\n✗ Total balance too low: ${total:.2f}")
            break
        
        # Consolidate if neither has enough for swap amount
        if usdt < amt and usdc < amt and total >= amt:
            if usdt < usdc:
                # Consolidate USDT into USDC
                if usdt > 0.1:
                    swap_raw = int(usdt * 0.99 * 1_000_000)
                    await do_swap(client, account, "USDT", "USDC", swap_raw, slip)
                    usdc = await get_balance(addr, "USDC")
                    usdt = 0
            else:
                # Consolidate USDC into USDT
                if usdc > 0.1:
                    swap_raw = int(usdc * 0.99 * 1_000_000)
                    await do_swap(client, account, "USDC", "USDT", swap_raw, slip)
                    usdt = await get_balance(addr, "USDT")
                    usdc = 0
        
        # Determine swap direction based on current balances
        if usdt >= usdc:
            tin, tout = "USDT", "USDC"
            bal = usdt
        else:
            tin, tout = "USDC", "USDT"
            bal = usdc
        
        remaining = vol - volume
        swap_amt = min(amt, remaining, bal * 0.99)  # Use 99% of balance max
        swap_raw = int(swap_amt * 1_000_000)
        
        if swap_raw < 100000:  # Less than $0.10
            print(f"\n\n✗ Swap amount too small: ${swap_amt:.2f}")
            break
        
        pct = min(100, volume / vol * 100)
        filled = int(25 * pct / 100)
        bar_str = f"[{'█' * filled}{'░' * (25 - filled)}]"
        fail_str = f" ({failed}✗)" if failed > 0 else ""
        print(f"\r{bar_str} ${volume:.0f}/${vol:.0f} | #{swap_num} {tin}→{tout} ${swap_amt:.0f}{fail_str}    ", end="", flush=True)
        
        ok, result = await do_swap(client, account, tin, tout, swap_raw, slip)
        
        if ok:
            done += 1
            volume += swap_amt
            consecutive_fails = 0
        else:
            failed += 1
            consecutive_fails += 1
        
        # Stop if too many consecutive failures
        if consecutive_fails >= max_consecutive_fails:
            print(f"\n\n✗ Stopped: {max_consecutive_fails} consecutive failures")
            break
        
        if volume < vol:
            await asyncio.sleep(delay)

    print(f"\r[{'█'*25}] ${volume:.0f}/${vol:.0f} | Done!                              ")
    print(f"\n✓ {done} swaps | ${volume:.0f} volume | {failed} failed\n")

def ensure_aip80_format(key: str) -> str:
    """
    Ensure key is in AIP-80 format for the SDK.
    AIP-80 format: ed25519-priv-0x<hex> or secp256k1-priv-0x<hex>
    See: https://github.com/aptos-foundation/AIPs/blob/main/aips/aip-80.md
    """
    # Already AIP-80 compliant
    if key.startswith("ed25519-priv-") or key.startswith("secp256k1-priv-"):
        return key
    # Convert raw hex to AIP-80 (assuming ed25519)
    if key.startswith("0x"):
        return f"ed25519-priv-{key}"
    return f"ed25519-priv-0x{key}"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--amount", type=float, default=5.0, help="$ per swap")
    p.add_argument("--volume", type=float, default=100.0, help="Target $ volume")
    p.add_argument("--slippage", type=float, default=0.5, help="Slippage %%")
    p.add_argument("--delay", type=float, default=2.0, help="Delay (s)")
    a = p.parse_args()

    key = os.environ.get("MOVEMENT_PRIVATE_KEY")
    if not key:
        print("Set MOVEMENT_PRIVATE_KEY (AIP-80 format: ed25519-priv-0x<hex>)")
        return

    # Ensure key is in AIP-80 format for SDK
    key = ensure_aip80_format(key)
    asyncio.run(farm(key, a.amount, a.volume, a.slippage, a.delay))

if __name__ == "__main__":
    main()
