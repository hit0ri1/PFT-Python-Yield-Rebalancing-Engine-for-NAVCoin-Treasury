#!/usr/bin/env python3
"""
NAVCoin Treasury Yield Monitoring Daemon
Tracks Morpho USDC and Pendle LP positions with automated rebalancing alerts
"""

import json
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict
from web3 import Web3
from web3.contract import Contract
import requests


@dataclass
class PositionConfig:
    """Configuration for a treasury position"""
    name: str
    protocol: str
    target_allocation_pct: float
    target_capital_usd: float
    entry_apy: float
    contract_address: str
    chain: str
    maturity_date: Optional[str] = None


@dataclass
class PositionState:
    """Current state of a treasury position"""
    name: str
    protocol: str
    current_value_usd: float
    current_apy: float
    tvl_usd: float
    allocation_pct: float
    health_score: float
    last_updated: str


@dataclass
class Alert:
    """Rebalancing or risk alert"""
    alert_type: str  # REBALANCING, CIRCUIT_BREAKER, WARNING
    severity: str    # CRITICAL, HIGH, MEDIUM, LOW
    position: str
    trigger: str
    current_value: float
    threshold_value: float
    action_required: str
    timestamp: str


class NAVCoinTreasuryMonitor:
    """Monitor NAVCoin treasury yield positions with automated alerts"""
    
    def __init__(self, treasury_address: str, alert_webhook: Optional[str] = None):
        self.treasury_address = treasury_address
        self.alert_webhook = alert_webhook
        self.total_treasury_usd = 50000.0
        self.yield_allocation_usd = 35000.0  # 70% of treasury
        
        # Initialize Web3 connections
        self.w3_arbitrum = Web3(Web3.HTTPProvider('https://arb1.arbitrum.io/rpc'))
        self.w3_mainnet = Web3(Web3.HTTPProvider('https://eth.llamarpc.com'))
        
        # Configure positions from NAVCoin Yield Base Strategy
        self.positions = self._initialize_positions()
        
        # Rebalancing parameters
        self.max_allocation_drift_pct = 10.0  # Trigger if drift >10%
        self.apy_compression_threshold = 30.0  # Alert if APY drops >30%
        self.tvl_collapse_threshold = 40.0    # Alert if TVL drops >40%
        self.depeg_threshold = 5.0             # Alert if stablecoin depegs >5%
        self.maturity_warning_days = 30        # Alert 30 days before maturity
        
        # Alert history
        self.alert_history: List[Alert] = []
    
    def _initialize_positions(self) -> List[PositionConfig]:
        """Initialize treasury positions from approved strategy"""
        return [
            PositionConfig(
                name="Pendle LP-reUSDe Jun 2026",
                protocol="Pendle",
                target_allocation_pct=40.0,
                target_capital_usd=14000.0,
                entry_apy=14.42,
                contract_address="0xPENDLE_REUSD_POOL_ADDRESS",  # Replace with actual
                chain="arbitrum",
                maturity_date="2026-06-25"
            ),
            PositionConfig(
                name="Morpho USDC Vaults",
                protocol="Morpho",
                target_allocation_pct=30.0,
                target_capital_usd=10500.0,
                entry_apy=10.0,  # Mid-range of 8-12%
                contract_address="0xMORPHO_USDC_VAULT_ADDRESS",  # Replace with actual
                chain="mainnet",
                maturity_date=None  # Perpetual
            ),
            PositionConfig(
                name="Pendle LP-sUSDai Oct 2026",
                protocol="Pendle",
                target_allocation_pct=30.0,
                target_capital_usd=10500.0,
                entry_apy=8.7,
                contract_address="0xPENDLE_SUSDAI_POOL_ADDRESS",  # Replace with actual
                chain="arbitrum",
                maturity_date="2026-10-15"
            )
        ]
    
    def fetch_pendle_pool_data(self, pool_address: str) -> Dict:
        """
        Fetch Pendle pool data from on-chain or API
        In production, use Pendle's SDK or direct contract calls
        """
        # Mock implementation - replace with actual Pendle API/contract calls
        # Example: pendle_sdk.get_pool_data(pool_address)
        
        # Simulating API call to Pendle
        try:
            # In production, query Pendle contract or API
            # For reUSDe: query pool TVL, current APY, LP token balance
            # For sUSDai: query pool TVL, current APY, LP token balance
            
            # Mock data for demonstration
            if "REUSD" in pool_address.upper():
                return {
                    "tvl_usd": 4670000.0,
                    "current_apy": 14.42,
                    "lp_token_balance": 14000.0,  # Our position size
                    "underlying_price": 1.0       # reUSD price
                }
            else:  # sUSDai
                return {
                    "tvl_usd": 11870000.0,
                    "current_apy": 8.7,
                    "lp_token_balance": 10500.0,
                    "underlying_price": 1.0
                }
        except Exception as e:
            print(f"Error fetching Pendle data: {e}")
            return {}
    
    def fetch_morpho_vault_data(self, vault_address: str) -> Dict:
        """
        Fetch Morpho vault data from on-chain
        In production, use Morpho's SDK or direct contract calls
        """
        # Mock implementation - replace with actual Morpho contract calls
        # Example: morpho_contract.totalAssets(), morpho_contract.totalSupply()
        
        try:
            # In production, query Morpho vault contract
            # Get: totalAssets, totalSupply, calculate share price
            # Our shares = balanceOf(treasury_address)
            
            # Mock data
            return {
                "tvl_usd": 2100000000.0,  # $2.1B protocol TVL
                "current_apy": 10.5,
                "vault_shares": 10500.0,  # Our position size
                "share_price": 1.0
            }
        except Exception as e:
            print(f"Error fetching Morpho data: {e}")
            return {}
    
    def calculate_position_state(self, position: PositionConfig) -> PositionState:
        """Calculate current state of a position"""
        
        if position.protocol == "Pendle":
            data = self.fetch_pendle_pool_data(position.contract_address)
            current_value = data.get("lp_token_balance", 0.0)
            current_apy = data.get("current_apy", 0.0)
            tvl = data.get("tvl_usd", 0.0)
        else:  # Morpho
            data = self.fetch_morpho_vault_data(position.contract_address)
            current_value = data.get("vault_shares", 0.0) * data.get("share_price", 1.0)
            current_apy = data.get("current_apy", 0.0)
            tvl = data.get("tvl_usd", 0.0)
        
        # Calculate allocation percentage
        allocation_pct = (current_value / self.yield_allocation_usd) * 100.0
        
        # Calculate health score (0-100)
        health_score = self._calculate_health_score(
            position, current_apy, tvl, allocation_pct
        )
        
        return PositionState(
            name=position.name,
            protocol=position.protocol,
            current_value_usd=current_value,
            current_apy=current_apy,
            tvl_usd=tvl,
            allocation_pct=allocation_pct,
            health_score=health_score,
            last_updated=datetime.utcnow().isoformat() + "Z"
        )
    
    def _calculate_health_score(self, position: PositionConfig, 
                                current_apy: float, tvl: float, 
                                allocation_pct: float) -> float:
        """Calculate position health score (0-100)"""
        score = 100.0
        
        # Deduct for APY compression
        apy_compression = ((position.entry_apy - current_apy) / position.entry_apy) * 100
        if apy_compression > 10:
            score -= min(20, apy_compression / 2)
        
        # Deduct for allocation drift
        allocation_drift = abs(allocation_pct - position.target_allocation_pct)
        if allocation_drift > 5:
            score -= min(15, allocation_drift)
        
        # Deduct for low TVL (if position is significant % of pool)
        if position.protocol == "Pendle" and tvl > 0:
            position_pct_of_pool = (position.target_capital_usd / tvl) * 100
            if position_pct_of_pool > 5:  # We're >5% of pool
                score -= 10
        
        return max(0.0, score)
    
    def check_allocation_drift(self, state: PositionState, 
                              position: PositionConfig) -> Optional[Alert]:
        """Check if allocation has drifted beyond thresholds"""
        drift = abs(state.allocation_pct - position.target_allocation_pct)
        
        # Critical: Position >50% or <20% of target
        if state.allocation_pct > 50.0 or state.allocation_pct < 20.0:
            return Alert(
                alert_type="REBALANCING",
                severity="CRITICAL",
                position=position.name,
                trigger="ALLOCATION_CRITICAL_DRIFT",
                current_value=state.allocation_pct,
                threshold_value=position.target_allocation_pct,
                action_required=f"Rebalance from {state.allocation_pct:.1f}% to {position.target_allocation_pct:.1f}%",
                timestamp=datetime.utcnow().isoformat() + "Z"
            )
        
        # Warning: Drift >10%
        elif drift > self.max_allocation_drift_pct:
            return Alert(
                alert_type="REBALANCING",
                severity="HIGH",
                position=position.name,
                trigger="ALLOCATION_DRIFT",
                current_value=state.allocation_pct,
                threshold_value=position.target_allocation_pct,
                action_required=f"Consider rebalancing: {drift:.1f}% drift detected",
                timestamp=datetime.utcnow().isoformat() + "Z"
            )
        
        return None
    
    def check_apy_compression(self, state: PositionState, 
                             position: PositionConfig) -> Optional[Alert]:
        """Check if APY has compressed beyond threshold"""
        compression_pct = ((position.entry_apy - state.current_apy) / position.entry_apy) * 100
        
        # Critical: APY dropped >50% (circuit breaker)
        if compression_pct > 50.0:
            return Alert(
                alert_type="CIRCUIT_BREAKER",
                severity="CRITICAL",
                position=position.name,
                trigger="APY_COLLAPSE",
                current_value=state.current_apy,
                threshold_value=position.entry_apy * 0.5,
                action_required=f"IMMEDIATE WITHDRAWAL: APY collapsed {compression_pct:.1f}%",
                timestamp=datetime.utcnow().isoformat() + "Z"
            )
        
        # High: APY dropped >30% (rebalancing trigger)
        elif compression_pct > self.apy_compression_threshold:
            return Alert(
                alert_type="REBALANCING",
                severity="HIGH",
                position=position.name,
                trigger="APY_COMPRESSION",
                current_value=state.current_apy,
                threshold_value=position.entry_apy * 0.7,
                action_required=f"Review alternatives: APY dropped {compression_pct:.1f}%",
                timestamp=datetime.utcnow().isoformat() + "Z"
            )
        
        return None
    
    def check_tvl_health(self, state: PositionState, 
                        position: PositionConfig,
                        previous_tvl: Optional[float] = None) -> Optional[Alert]:
        """Check TVL health and collapse risk"""
        
        # Circuit breaker: TVL collapsed >40% (if we have 7-day history)
        if previous_tvl and previous_tvl > 0:
            tvl_drop_pct = ((previous_tvl - state.tvl_usd) / previous_tvl) * 100
            
            if tvl_drop_pct > self.tvl_collapse_threshold:
                return Alert(
                    alert_type="CIRCUIT_BREAKER",
                    severity="CRITICAL",
                    position=position.name,
                    trigger="TVL_COLLAPSE",
                    current_value=state.tvl_usd,
                    threshold_value=previous_tvl * 0.6,
                    action_required=f"IMMEDIATE WITHDRAWAL: TVL dropped {tvl_drop_pct:.1f}% in 7 days",
                    timestamp=datetime.utcnow().isoformat() + "Z"
                )
        
        # Warning: Position is >10% of pool TVL (concentration risk)
        if position.protocol == "Pendle" and state.tvl_usd > 0:
            position_pct = (state.current_value_usd / state.tvl_usd) * 100
            if position_pct > 10.0:
                return Alert(
                    alert_type="WARNING",
                    severity="MEDIUM",
                    position=position.name,
                    trigger="HIGH_CONCENTRATION",
                    current_value=position_pct,
                    threshold_value=10.0,
                    action_required=f"Monitor liquidity: Position is {position_pct:.1f}% of pool",
                    timestamp=datetime.utcnow().isoformat() + "Z"
                )
        
        return None
    
    def check_maturity_risk(self, position: PositionConfig) -> Optional[Alert]:
        """Check if position is approaching maturity"""
        if not position.maturity_date:
            return None
        
        maturity = datetime.fromisoformat(position.maturity_date)
        days_to_maturity = (maturity - datetime.utcnow()).days
        
        if days_to_maturity <= self.maturity_warning_days:
            return Alert(
                alert_type="REBALANCING",
                severity="HIGH" if days_to_maturity <= 7 else "MEDIUM",
                position=position.name,
                trigger="MATURITY_APPROACHING",
                current_value=float(days_to_maturity),
                threshold_value=30.0,
                action_required=f"Identify successor pool: {days_to_maturity} days to maturity",
                timestamp=datetime.utcnow().isoformat() + "Z"
            )
        
        return None
    
    def check_stablecoin_peg(self, position: PositionConfig) -> Optional[Alert]:
        """Check underlying stablecoin peg health"""
        # In production, query Chainlink price feeds or DEX prices
        # For reUSD, sUSDai, USDC
        
        # Mock: Simulate price check
        if "reUSD" in position.name:
            price = 1.0  # Fetch actual price in production
            stablecoin = "reUSD"
        elif "sUSDai" in position.name:
            price = 1.0
            stablecoin = "sUSDai"
        else:
            price = 1.0
            stablecoin = "USDC"
        
        # Circuit breaker: Depeg >5%
        if abs(price - 1.0) > 0.05:
            return Alert(
                alert_type="CIRCUIT_BREAKER",
                severity="CRITICAL",
                position=position.name,
                trigger="STABLECOIN_DEPEG",
                current_value=price,
                threshold_value=1.0,
                action_required=f"IMMEDIATE WITHDRAWAL: {stablecoin} depegged to ${price:.4f}",
                timestamp=datetime.utcnow().isoformat() + "Z"
            )
        
        # Warning: Depeg >1%
        elif abs(price - 1.0) > 0.01:
            return Alert(
                alert_type="WARNING",
                severity="MEDIUM",
                position=position.name,
                trigger="STABLECOIN_DEPEG_WARNING",
                current_value=price,
                threshold_value=1.0,
                action_required=f"Monitor closely: {stablecoin} at ${price:.4f}",
                timestamp=datetime.utcnow().isoformat() + "Z"
            )
        
        return None
    
    def send_alert(self, alert: Alert):
        """Send alert via webhook or log to console"""
        alert_json = json.dumps(asdict(alert), indent=2)
        
        print(f"\n{'='*60}")
        print(f"🚨 ALERT: {alert.severity} - {alert.alert_type}")
        print(f"{'='*60}")
        print(alert_json)
        print(f"{'='*60}\n")
        
        # Send to webhook if configured
        if self.alert_webhook:
            try:
                response = requests.post(
                    self.alert_webhook,
                    json=asdict(alert),
                    headers={"Content-Type": "application/json"}
                )
                print(f"Alert sent to webhook: {response.status_code}")
            except Exception as e:
                print(f"Failed to send webhook: {e}")
        
        # Store in history
        self.alert_history.append(alert)
    
    def run_monitoring_cycle(self) -> Dict:
        """Run complete monitoring cycle for all positions"""
        print(f"\n{'#'*60}")
        print(f"NAVCoin Treasury Monitor - {datetime.utcnow().isoformat()}Z")
        print(f"{'#'*60}\n")
        
        cycle_results = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "positions": [],
            "alerts": [],
            "portfolio_health": 0.0
        }
        
        total_value = 0.0
        total_health = 0.0
        
        for position in self.positions:
            print(f"Checking {position.name}...")
            
            # Get current state
            state = self.calculate_position_state(position)
            total_value += state.current_value_usd
            total_health += state.health_score
            
            cycle_results["positions"].append(asdict(state))
            
            # Run all checks
            checks = [
                self.check_allocation_drift(state, position),
                self.check_apy_compression(state, position),
                self.check_tvl_health(state, position),
                self.check_maturity_risk(position),
                self.check_stablecoin_peg(position)
            ]
            
            # Process alerts
            for alert in checks:
                if alert:
                    self.send_alert(alert)
                    cycle_results["alerts"].append(asdict(alert))
        
        # Calculate portfolio metrics
        cycle_results["portfolio_health"] = total_health / len(self.positions)
        cycle_results["total_value_usd"] = total_value
        cycle_results["target_value_usd"] = self.yield_allocation_usd
        cycle_results["value_drift_usd"] = total_value - self.yield_allocation_usd
        
        print(f"\nPortfolio Summary:")
        print(f"  Total Value: ${total_value:,.2f}")
        print(f"  Target Value: ${self.yield_allocation_usd:,.2f}")
        print(f"  Drift: ${total_value - self.yield_allocation_usd:,.2f}")
        print(f"  Health Score: {cycle_results['portfolio_health']:.1f}/100")
        print(f"  Alerts Generated: {len(cycle_results['alerts'])}")
        
        return cycle_results
    
    def run_daemon(self, interval_seconds: int = 3600):
        """Run monitoring daemon continuously"""
        print("Starting NAVCoin Treasury Monitoring Daemon...")
        print(f"Monitoring interval: {interval_seconds}s ({interval_seconds/3600:.1f} hours)")
        
        while True:
            try:
                results = self.run_monitoring_cycle()
                
                # Save results to log file
                timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
                with open(f"monitor_log_{timestamp}.json", "w") as f:
                    json.dump(results, f, indent=2)
                
                print(f"\nNext check in {interval_seconds}s...")
                time.sleep(interval_seconds)
                
            except KeyboardInterrupt:
                print("\nDaemon stopped by user")
                break
            except Exception as e:
                print(f"Error in monitoring cycle: {e}")
                time.sleep(60)  # Wait 1 minute before retry


def main():
    """Main entry point"""
    
    # Configuration
    TREASURY_ADDRESS = "0xNAVCoinTreasuryAddress"  # Replace with actual
    ALERT_WEBHOOK = None  # Set to your webhook URL (Slack, Discord, etc)
    
    # Initialize monitor
    monitor = NAVCoinTreasuryMonitor(
        treasury_address=TREASURY_ADDRESS,
        alert_webhook=ALERT_WEBHOOK
    )
    
    # Run single check (for testing)
    print("Running single monitoring cycle...\n")
    results = monitor.run_monitoring_cycle()
    
    # Save results
    with open("monitor_output.json", "w") as f:
        json.dump(results, f, indent=2)
    
    print("\n✓ Monitoring cycle complete")
    print("Results saved to monitor_output.json")
    
    # Uncomment to run as daemon (continuous monitoring)
    # monitor.run_daemon(interval_seconds=3600)  # Check every hour


if __name__ == "__main__":
    main()
