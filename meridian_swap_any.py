"""
Meridian Swap - Any Token Pair on Movement Mainnet
Dynamically fetches tokens and pools from on-chain data.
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
AMM = "0xfbdb3da73efcfa742d542f152d65fc6da7b55dee864cd66475213e4be18c9d54"

# Known high-TVL pools (skip scanning for these)
KNOWN_POOLS = {
    ("USDT.E", "USDC.E"): "0x78f3de4897720dbf03ada5c018c35a5ea41f9351bb5a80405091d18bb4fe7d1a",
    ("USDA", "SUSDA"): "0x8026a78385367f4e445d663146953614f26f6e6888f67c328be683c878f083a4",
    ("MOVE", "USDC.E"): "0xa0454b18a94f9d0276176ba3ceba900fb28d179aa9bc276c07b2116b5e6d962a",
    ("USDC.E", "USDE"): "0x94948aaa238e410dbe70a9c2947cfd326438227937fd28520627fdc4bd766f62",
    ("SUSDE", "USDC.E"): "0x9db5a11cb31c4b4f6a4be35c49f56be88d9a22216b57b8a7ce6690543ef1db34",
    ("USDT.E", "USDA"): "0x26bafc66520d8becbd3279e4eabcb569eba669d0b167ec7eccb62d63ffcd2096",
    ("MOVE", "TT"): "0x965f5bec2e7ce25ecfa3b77b6af8ce4da60ef7090a91e275e5ba80d74b1e17",
    ("ARAP", "USDT.E"): "0x46a8b56112ff1c2de7016e9514df8602d2ec9ce5d9bf923756d8f619f009641a",
    ("MOVE", "CAPY"): "0xb0a93c91db3f0f279d64f10fe2a2f02f59e2af41f4d945f63c8a25768be2fd4f",
    ("USDT.E", "YYC"): "0xfe72b17a27159b2f3dbf1433ba2730dd5bcfd8a3526426c46a814dfee674bc0c",
    ("USDC.E", "WETH.E"): "0xdf63eb2ddc6821f0ab126f8f056cc346172c4079daa84c343e41bccda0838231",
    ("USDT.E", "CAPY"): "0x67b19f28d7ceb72306c07ab57e176ca7e6d7876eed31fd0ebfe7cf0e8883f4b8",
    ("MOVE", "MSD"): "0x2bb964d0376a3bbba8690fc914ab837fcc9d0900b1297f297bc83a45e9dd730a",
}

# Known tokens
KNOWN_TOKENS = {
    "USDT.E": {"address": "0x447721a30109c662dde9c73a0c2c9c9c459fb5e5a9c92f03c50fa69737f5d08d", "decimals": 6},
    "USDC.E": {"address": "0x83121c9f9b0527d1f056e21a950d6bf3b9e9e2e8353d0e95ccea726713cbea39", "decimals": 6},
    "MOVE": {"address": "0xa", "decimals": 8},
    "USDA": {"address": "0x48b904a97eafd065ced05168ec44638a63e1e3bcaec49699f6b8dabbd1424650", "decimals": 8},
    "SUSDA": {"address": "0xe699e6c1733462632821b6e5b954c0ed3aa9ad1efb70b6ce92616952ade89258", "decimals": 8},
    "WETH.E": {"address": "0x908828f4fb0213d4034c3ded1630bbd904e8a3a6bf3c63270887f0b06653a376", "decimals": 8},
    "WBTC.E": {"address": "0xb06f29f24dde9c6daeec1f930f14a441a8d6c0fbea590725e88b340af3e1939c", "decimals": 8},
    "USDE": {"address": "0x9d146a4c9472a7e7b0dbc72da0eafb02b54173a956ef22a9fba29756f8661c6c", "decimals": 6},
    "SUSDE": {"address": "0x74f0c7504507f7357f8a218cc70ce3fc0f4b4e9eb8474e53ca778cb1e0c6dcc5", "decimals": 6},
}

# Cache for token metadata
_token_cache = {}
_pool_cache = {}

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


async def fetch_token_metadata(addr: str) -> dict | None:
    """Fetch token metadata from chain"""
    if addr in _token_cache:
        return _token_cache[addr]
    try:
        async with httpx.AsyncClient() as c:
            r = await c.get(f"{RPC}/accounts/{addr}/resources", timeout=10)
            for res in r.json():
                if 'fungible_asset::Metadata' in res['type']:
                    meta = res['data']
                    _token_cache[addr] = {
                        'address': addr,
                        'symbol': meta['symbol'],
                        'name': meta['name'],
                        'decimals': int(meta['decimals'])
                    }
                    return _token_cache[addr]
    except Exception as e:
        print(f"Error fetching token {addr}: {e}")
    return None


async def fetch_all_tokens() -> dict:
    """Fetch all known tokens from MeridianAMM fees_metadata"""
    tokens = {}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"{RPC}/accounts/{AMM}/resources")
            addrs = []
            for res in r.json():
                if 'MeridianAMM' in res['type']:
                    addrs = [t['inner'] for t in res['data']['fees_metadata']]
                    break
            
            # Fetch all token metadata in parallel
            async def fetch_one(addr):
                try:
                    r = await c.get(f"{RPC}/accounts/{addr}/resources")
                    for res in r.json():
                        if 'fungible_asset::Metadata' in res['type']:
                            meta = res['data']
                            return {
                                'address': addr,
                                'symbol': meta['symbol'],
                                'name': meta['name'],
                                'decimals': int(meta['decimals'])
                            }
                except Exception:
                    pass
                return None
            
            results = await asyncio.gather(*[fetch_one(a) for a in addrs])
            for meta in results:
                if meta and meta.get('symbol'):
                    _token_cache[meta['address']] = meta
                    tokens[meta['symbol'].upper()] = meta
    except Exception as e:
        print(f"Error fetching tokens: {e}")
    return tokens


async def fetch_all_pools() -> list:
    """Fetch all pools from MeridianAMM (inline + big_vec)"""
    all_pools = []
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(f"{RPC}/accounts/{AMM}/resources")
            amm_data = None
            for res in r.json():
                if 'MeridianAMM' in res['type']:
                    amm_data = res['data']
                    break
            
            if not amm_data:
                return []
            
            # Inline pools
            all_pools = [p['inner'] for p in amm_data['pools']['inline_vec']]
            
            # Big vec pools
            big_vec = amm_data['pools']['big_vec']['vec']
            if big_vec:
                bv = big_vec[0]
                table_handle = bv['buckets']['inner']['handle']
                num_buckets = int(bv['buckets']['length'])
                
                for bucket_idx in range(num_buckets):
                    try:
                        r = await c.post(f"{RPC}/tables/{table_handle}/item", json={
                            "key_type": "u64",
                            "value_type": "vector<0x1::object::Object<0xfbdb3da73efcfa742d542f152d65fc6da7b55dee864cd66475213e4be18c9d54::pool::Pool>>",
                            "key": str(bucket_idx)
                        })
                        if r.status_code == 200:
                            for item in r.json():
                                all_pools.append(item['inner'])
                    except Exception:
                        pass
    except Exception as e:
        print(f"Error fetching pools: {e}")
    return all_pools


async def fetch_pool_for_pair(token_a_sym: str, token_b_sym: str) -> dict | None:
    """Find pool for token pair - checks known pools first for speed"""
    # Normalize symbols
    sym_a = token_a_sym.upper().replace(".", ".")
    sym_b = token_b_sym.upper().replace(".", ".")
    
    # Check known pools first (instant, no network calls)
    key1 = (sym_a, sym_b)
    key2 = (sym_b, sym_a)
    pool_addr = KNOWN_POOLS.get(key1) or KNOWN_POOLS.get(key2)
    
    if pool_addr:
        # Get token addresses from known tokens or fetch
        ta = KNOWN_TOKENS.get(sym_a)
        tb = KNOWN_TOKENS.get(sym_b)
        if ta and tb:
            return {
                'address': pool_addr,
                'assets': [ta['address'].lower(), tb['address'].lower()],
                'data': {'assets_metadata': [{'inner': ta['address']}, {'inner': tb['address']}]},
                'tvl': 0  # Not needed for swap
            }
    
    # Fallback: scan all pools (slow)
    print("Pool not in cache, scanning all pools...")
    
    # Get token addresses
    tokens = await fetch_all_tokens()
    ta = tokens.get(sym_a)
    tb = tokens.get(sym_b)
    if not ta or not tb:
        return None
    
    token_a = ta['address']
    token_b = tb['address']
    
    key = tuple(sorted([token_a.lower(), token_b.lower()]))
    if key in _pool_cache:
        return _pool_cache[key]
    
    all_pools = await fetch_all_pools()
    best_pool = None
    best_tvl = 0
    
    async with httpx.AsyncClient(timeout=15) as c:
        for pool_addr in all_pools:
            try:
                r = await c.get(f"{RPC}/accounts/{pool_addr}/resources")
                pool_data = None
                for res in r.json():
                    if res['type'].endswith('::Pool'):
                        pool_data = res['data']
                        break
                
                if not pool_data:
                    continue
                
                assets = [a['inner'].lower() for a in pool_data['assets_metadata']]
                if token_a.lower() not in assets or token_b.lower() not in assets:
                    continue
                
                # Calculate TVL
                tvl = 0
                for a in pool_data['assets_metadata']:
                    addr = a['inner']
                    meta = _token_cache.get(addr) or await fetch_token_metadata(addr)
                    if meta:
                        r2 = await c.post(f"{RPC}/view", json={
                            "function": "0x1::primary_fungible_store::balance",
                            "type_arguments": ["0x1::fungible_asset::Metadata"],
                            "arguments": [pool_addr, addr]
                        })
                        if r2.status_code == 200:
                            bal = int(r2.json()[0]) / (10 ** meta['decimals'])
                            tvl += bal
                
                if tvl > best_tvl:
                    best_tvl = tvl
                    best_pool = {'address': pool_addr, 'assets': assets, 'data': pool_data, 'tvl': tvl}
            except Exception:
                continue
    
    if best_pool:
        _pool_cache[key] = best_pool
    return best_pool


async def get_balance(addr: str, token_addr: str, decimals: int) -> float:
    """Get balance using view function"""
    async with httpx.AsyncClient() as c:
        r = await c.post(f"{RPC}/view", json={
            "function": "0x1::primary_fungible_store::balance",
            "type_arguments": ["0x1::fungible_asset::Metadata"],
            "arguments": [addr, token_addr]
        }, timeout=10)
        if r.status_code == 200:
            data = r.json()
            if data and len(data) > 0:
                return int(data[0]) / (10 ** decimals)
    return 0.0


async def do_swap(client, account, tin_addr: str, tout_addr: str, pool_addr: str, 
                  amt_raw: int, slippage: float, retries: int = 3):
    """Execute swap on Meridian"""
    tin_norm, tout_norm = norm(tin_addr), norm(tout_addr)
    pool_norm, router = norm(pool_addr), norm(ROUTER)
    minout = int(amt_raw * (100 - slippage) / 100)
    
    args = [
        enc_vec([pool_norm]), 
        enc_vec([tout_norm]), 
        enc_u64(amt_raw), 
        enc_addr(tin_norm), 
        enc_u64(minout)
    ]
    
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
                await asyncio.sleep(1 + attempt)
            continue
    return False, last_err


def ensure_aip80_format(key: str) -> str:
    """Ensure key is in AIP-80 format for the SDK."""
    if key.startswith("ed25519-priv-") or key.startswith("secp256k1-priv-"):
        return key
    if key.startswith("0x"):
        return f"ed25519-priv-{key}"
    return f"ed25519-priv-0x{key}"


async def list_tokens():
    """List all available tokens"""
    print("\nFetching tokens from Meridian...\n")
    tokens = await fetch_all_tokens()
    
    print(f"{'Symbol':<12} {'Decimals':<10} {'Address'}")
    print("-" * 80)
    for symbol, data in sorted(tokens.items()):
        print(f"{symbol:<12} {data['decimals']:<10} {data['address']}")
    print(f"\nTotal: {len(tokens)} tokens")
    return tokens


async def find_best_pool(min_tvl: float = 50000) -> dict | None:
    """Find the best pool for volume based on TVL, fees, and type."""
    all_pools = await fetch_all_pools()
    print(f"Scanning {len(all_pools)} pools...")
    
    async def score_pool(c, pool_addr):
        try:
            r = await c.get(f"{RPC}/accounts/{pool_addr}/resources")
            pool_data = None
            pool_type = "v2"
            
            resources = r.json()
            for res in resources:
                if res['type'].endswith('::Pool'):
                    pool_data = res['data']
                    pt = pool_data.get('pool_type', 101)
                    if pt == 100:
                        pool_type = "stable"
                    elif pt == 102:
                        pool_type = "metastable"
            
            for res in resources:
                if 'MetaStablePool' in res['type']:
                    pool_type = "metastable"
                    break
                elif 'StablePool' in res['type'] and pool_type != "metastable":
                    pool_type = "stable"
            
            if not pool_data:
                return None
            
            # Get tokens and TVL
            tokens = []
            tvl = 0
            for a in pool_data['assets_metadata']:
                addr = a['inner']
                if addr not in _token_cache:
                    r2 = await c.get(f"{RPC}/accounts/{addr}/resources")
                    for res in r2.json():
                        if 'fungible_asset::Metadata' in res['type']:
                            meta = res['data']
                            _token_cache[addr] = {
                                'address': addr,
                                'symbol': meta['symbol'],
                                'decimals': int(meta['decimals'])
                            }
                            break
                
                meta = _token_cache.get(addr)
                if meta:
                    tokens.append(meta)
                    r3 = await c.post(f"{RPC}/view", json={
                        "function": "0x1::primary_fungible_store::balance",
                        "type_arguments": ["0x1::fungible_asset::Metadata"],
                        "arguments": [pool_addr, addr]
                    })
                    if r3.status_code == 200:
                        bal = int(r3.json()[0]) / (10 ** meta['decimals'])
                        tvl += bal
            
            if tvl < min_tvl or len(tokens) != 2:
                return None
            
            # Calculate score
            fee_bps = int(pool_data.get('swap_fee_bps', 30))
            tvl_score = math.log10(tvl) * 3
            fee_score = 10 / fee_bps if fee_bps > 0 else 10
            type_scores = {"stable": 5, "metastable": 3, "v2": 1}
            type_score = type_scores.get(pool_type, 1)
            total_score = tvl_score + fee_score + type_score
            
            return {
                'address': pool_addr,
                'tokens': tokens,
                'tvl': tvl,
                'fee_bps': fee_bps,
                'type': pool_type,
                'score': total_score
            }
        except Exception:
            return None
    
    async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=20)) as c:
        # Process in parallel batches
        results = []
        batch_size = 20
        for i in range(0, len(all_pools), batch_size):
            batch = all_pools[i:i+batch_size]
            batch_results = await asyncio.gather(*[score_pool(c, p) for p in batch])
            results.extend([r for r in batch_results if r])
            print(f"\rProcessed {min(i+batch_size, len(all_pools))}/{len(all_pools)}...", end="", flush=True)
        print()
    
    if not results:
        return None
    
    # Return highest scoring pool
    return max(results, key=lambda x: x['score'])


async def list_pools(min_tvl: float = 50000):
    """List all pools with TVL above threshold"""
    print(f"\nFetching pools from Meridian (TVL >= ${min_tvl:,.0f})...\n")
    
    all_pools = await fetch_all_pools()
    print(f"Found {len(all_pools)} total pools, fetching details...")
    
    async def fetch_pool_details(c, pool_addr):
        try:
            r = await c.get(f"{RPC}/accounts/{pool_addr}/resources")
            pool_data = None
            pool_type_tag = "v2"  # default
            
            resources = r.json()
            for res in resources:
                if res['type'].endswith('::Pool'):
                    pool_data = res['data']
                    # Determine pool type from pool_type field
                    pt = pool_data.get('pool_type', 101)
                    if pt == 100:
                        pool_type_tag = "stable"
                    elif pt == 101:
                        pool_type_tag = "v2"
                    elif pt == 102:
                        pool_type_tag = "metastable"
            
            # Double check with resource types
            for res in resources:
                if 'MetaStablePool' in res['type']:
                    pool_type_tag = "metastable"
                    break
                elif 'StablePool' in res['type'] and pool_type_tag != "metastable":
                    pool_type_tag = "stable"
                elif 'WeightedPool' in res['type']:
                    pool_type_tag = "v2"
            
            if not pool_data:
                return None
            
            tokens = []
            tvl = 0
            for a in pool_data['assets_metadata']:
                addr = a['inner']
                # Fetch token metadata if not cached
                if addr not in _token_cache:
                    r2 = await c.get(f"{RPC}/accounts/{addr}/resources")
                    for res in r2.json():
                        if 'fungible_asset::Metadata' in res['type']:
                            meta = res['data']
                            _token_cache[addr] = {
                                'address': addr,
                                'symbol': meta['symbol'],
                                'decimals': int(meta['decimals'])
                            }
                            break
                
                meta = _token_cache.get(addr)
                if meta:
                    tokens.append(meta['symbol'])
                    r3 = await c.post(f"{RPC}/view", json={
                        "function": "0x1::primary_fungible_store::balance",
                        "type_arguments": ["0x1::fungible_asset::Metadata"],
                        "arguments": [pool_addr, addr]
                    })
                    if r3.status_code == 200:
                        bal = int(r3.json()[0]) / (10 ** meta['decimals'])
                        tvl += bal
                else:
                    tokens.append(addr[:8])
            
            return {'pair': ' / '.join(tokens), 'tvl': tvl, 'address': pool_addr, 'type': pool_type_tag}
        except Exception:
            return None
    
    async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=20)) as c:
        # Process in batches of 20 for parallel fetching
        pools_data = []
        batch_size = 20
        for i in range(0, len(all_pools), batch_size):
            batch = all_pools[i:i+batch_size]
            results = await asyncio.gather(*[fetch_pool_details(c, p) for p in batch])
            for r in results:
                if r and r['tvl'] >= min_tvl:
                    pools_data.append(r)
            print(f"\rProcessed {min(i+batch_size, len(all_pools))}/{len(all_pools)}...", end="", flush=True)
    
    print("\n")
    
    # Sort by TVL descending
    pools_data.sort(key=lambda x: x['tvl'], reverse=True)
    
    print(f"{'Pair':<25} {'Type':<12} {'TVL':>15} {'Pool Address'}")
    print("-" * 105)
    for p in pools_data:
        print(f"{p['pair']:<25} {p['type']:<12} ${p['tvl']:>14,.2f} {p['address']}")
    
    print(f"\nShowing {len(pools_data)} pools with TVL >= ${min_tvl:,.0f}")


async def farm(pk: str, token_a: str, token_b: str, amt: float, vol: float, slip: float, delay: float, 
               preloaded_pool: dict = None):
    """Run swap volume between any two tokens"""
    account = Account.load_key(pk)
    addr = str(account.address())
    
    sym_a = token_a.upper()
    sym_b = token_b.upper()
    
    # Use preloaded pool or fetch
    if preloaded_pool:
        ta, tb = preloaded_pool['tokens']
        pool = preloaded_pool
    else:
        # Try known tokens first (fast)
        ta = KNOWN_TOKENS.get(sym_a)
        tb = KNOWN_TOKENS.get(sym_b)
        
        if ta:
            ta = {'address': ta['address'], 'decimals': ta['decimals'], 'symbol': sym_a}
        if tb:
            tb = {'address': tb['address'], 'decimals': tb['decimals'], 'symbol': sym_b}
        
        # Fallback to fetching if not known
        if not ta or not tb:
            print(f"\nFetching token info...")
            tokens = await fetch_all_tokens()
            ta = ta or tokens.get(sym_a)
            tb = tb or tokens.get(sym_b)
        
        if not ta:
            print(f"✗ Token '{token_a}' not found. Use --list to see available tokens.")
            return
        if not tb:
            print(f"✗ Token '{token_b}' not found. Use --list to see available tokens.")
            return
        
        print(f"Finding pool for {ta['symbol']} <-> {tb['symbol']}...")
        pool = await fetch_pool_for_pair(sym_a, sym_b)
        
        if not pool:
            print(f"✗ No pool found for {ta['symbol']} <-> {tb['symbol']}")
            return
        
        print(f"Pool: {pool['address'][:16]}...")
    
    # Get balances
    bal_a = await get_balance(addr, ta['address'], ta['decimals'])
    bal_b = await get_balance(addr, tb['address'], tb['decimals'])
    
    total = bal_a + bal_b
    min_swap = min(amt, vol)
    est_swaps = math.ceil(vol / amt)
    
    print(f"\nMeridian Volume Farm | ${amt} x ~{est_swaps} swaps = ${vol}")
    print(f"Pair: {ta['symbol']} <-> {tb['symbol']}")
    print(f"Wallet: {addr[:10]}...{addr[-6:]}")
    print(f"Balance: {bal_a:.4f} {ta['symbol']} | {bal_b:.4f} {tb['symbol']}")
    
    if total < min_swap:
        print(f"\n✗ Need at least ${min_swap} total!")
        return
    
    client = RestClient(RPC)
    done, failed, volume = 0, 0, 0.0
    consecutive_fails = 0
    max_consecutive_fails = 5
    min_balance = 0.001
    
    # Consolidate if needed
    if bal_a < min_swap and bal_b < min_swap and total >= min_swap:
        if bal_a < bal_b:
            swap_raw = int(bal_a * 0.99 * (10 ** ta['decimals']))
            if swap_raw > 0:
                print(f"Consolidating {ta['symbol']}→{tb['symbol']}...", end="", flush=True)
                ok, _ = await do_swap(client, account, ta['address'], tb['address'], 
                                      pool['address'], swap_raw, slip)
                print(" ✓" if ok else " ✗")
                bal_a = await get_balance(addr, ta['address'], ta['decimals'])
                bal_b = await get_balance(addr, tb['address'], tb['decimals'])
        else:
            swap_raw = int(bal_b * 0.99 * (10 ** tb['decimals']))
            if swap_raw > 0:
                print(f"Consolidating {tb['symbol']}→{ta['symbol']}...", end="", flush=True)
                ok, _ = await do_swap(client, account, tb['address'], ta['address'], 
                                      pool['address'], swap_raw, slip)
                print(" ✓" if ok else " ✗")
                bal_a = await get_balance(addr, ta['address'], ta['decimals'])
                bal_b = await get_balance(addr, tb['address'], tb['decimals'])
    
    print()
    swap_num = 0
    
    while volume < vol:
        swap_num += 1
        
        # Refresh balances
        bal_a = await get_balance(addr, ta['address'], ta['decimals'])
        bal_b = await get_balance(addr, tb['address'], tb['decimals'])
        total = bal_a + bal_b
        
        if total < min_balance:
            print(f"\n\n✗ Total balance too low: {total:.6f}")
            break
        
        # Determine swap direction
        if bal_a >= bal_b:
            tin, tout = ta, tb
            bal = bal_a
        else:
            tin, tout = tb, ta
            bal = bal_b
        
        remaining = vol - volume
        swap_amt = min(amt, remaining, bal * 0.99)
        swap_raw = int(swap_amt * (10 ** tin['decimals']))
        
        if swap_raw < 100:
            print(f"\n\n✗ Swap amount too small")
            break
        
        pct = min(100, volume / vol * 100)
        filled = int(25 * pct / 100)
        bar_str = f"[{'█' * filled}{'░' * (25 - filled)}]"
        fail_str = f" ({failed}✗)" if failed > 0 else ""
        print(f"\r{bar_str} ${volume:.0f}/${vol:.0f} | #{swap_num} {tin['symbol']}→{tout['symbol']} ${swap_amt:.2f}{fail_str}    ", end="", flush=True)
        
        ok, result = await do_swap(client, account, tin['address'], tout['address'], 
                                   pool['address'], swap_raw, slip)
        
        if ok:
            done += 1
            volume += swap_amt
            consecutive_fails = 0
        else:
            failed += 1
            consecutive_fails += 1
        
        if consecutive_fails >= max_consecutive_fails:
            print(f"\n\n✗ Stopped: {max_consecutive_fails} consecutive failures")
            break
        
        if volume < vol:
            await asyncio.sleep(delay)

    print(f"\r[{'█'*25}] ${volume:.0f}/${vol:.0f} | Done!                              ")
    print(f"\n✓ {done} swaps | ${volume:.0f} volume | {failed} failed\n")


async def auto_farm(pk: str, amt: float, vol: float, slip: float, delay: float):
    """Auto-detect best pool and run volume"""
    print("\nAuto-detecting best pool for volume...")
    best = await find_best_pool()
    
    if not best:
        print("✗ No suitable pool found")
        return
    
    t1, t2 = best['tokens']
    print(f"✓ Best pool: {t1['symbol']} / {t2['symbol']} ({best['type']})")
    print(f"  TVL: ${best['tvl']:,.2f} | Fee: {best['fee_bps']} bps | Score: {best['score']:.1f}")
    
    # Run farm with preloaded pool (skip re-scanning)
    await farm(pk, t1['symbol'], t2['symbol'], amt, vol, slip, delay, preloaded_pool=best)


def main():
    p = argparse.ArgumentParser(description="Meridian Swap - Any Token Pair")
    p.add_argument("--list", action="store_true", help="List available tokens")
    p.add_argument("--pools", action="store_true", help="List pools with TVL")
    p.add_argument("--auto", action="store_true", help="Auto-detect best pool")
    p.add_argument("--min-tvl", type=float, default=50000, help="Min TVL filter for --pools (default: 50000)")
    p.add_argument("--token-a", "-a", type=str, help="First token symbol (e.g., USDT.e)")
    p.add_argument("--token-b", "-b", type=str, help="Second token symbol (e.g., USDC.e)")
    p.add_argument("--amount", type=float, default=5.0, help="$ per swap (default: 5)")
    p.add_argument("--volume", type=float, default=100.0, help="Target $ volume (default: 100)")
    p.add_argument("--slippage", type=float, default=0.5, help="Slippage %% (default: 0.5)")
    p.add_argument("--delay", type=float, default=2.0, help="Delay between swaps in seconds (default: 2)")
    a = p.parse_args()

    if a.list:
        asyncio.run(list_tokens())
        return

    if a.pools:
        asyncio.run(list_pools(a.min_tvl))
        return

    key = os.environ.get("MOVEMENT_PRIVATE_KEY")
    if not key:
        print("Set MOVEMENT_PRIVATE_KEY env var (AIP-80 format: ed25519-priv-0x<hex>)")
        print("\nUsage:")
        print("  python meridian_swap_any.py --auto                    # auto-detect best pool")
        print("  python meridian_swap_any.py -a USDT.e -b USDC.e       # specific pair")
        print("  python meridian_swap_any.py --list                    # see tokens")
        print("  python meridian_swap_any.py --pools                   # see pools with TVL")
        return

    key = ensure_aip80_format(key)
    
    if a.auto:
        # Auto-detect best pool (scans all pools)
        asyncio.run(auto_farm(key, a.amount, a.volume, a.slippage, a.delay))
    else:
        # Use specified tokens or default to USDT.e/USDC.e
        token_a = a.token_a or "USDT.e"
        token_b = a.token_b or "USDC.e"
        asyncio.run(farm(key, token_a, token_b, a.amount, a.volume, a.slippage, a.delay))


if __name__ == "__main__":
    main()
