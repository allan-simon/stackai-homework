#!/usr/bin/env python3
"""
Chaos Monkey for Vector DB Cluster

Randomly stops/restarts vectordb nodes to demonstrate Raft cluster resilience.
Safe by design: never takes down majority (max 1 node at a time in 3-node cluster).
"""

import os
import random
import time
from datetime import datetime
from typing import List

import docker


class ChaosMonkey:
    """Chaos monkey that safely disrupts a Raft cluster."""

    def __init__(
        self,
        target_containers: List[str],
        min_interval: int = 30,
        max_interval: int = 120,
        disruption_duration: int = 15,
        enabled: bool = True,
    ):
        """
        Initialize chaos monkey.

        Args:
            target_containers: List of container names to target (e.g., ['vectordb-node-1', 'vectordb-node-2'])
            min_interval: Minimum seconds between chaos events
            max_interval: Maximum seconds between chaos events
            disruption_duration: How long to keep container stopped (seconds)
            enabled: Whether chaos monkey is active
        """
        self.client = docker.from_env()
        self.target_containers = target_containers
        self.min_interval = min_interval
        self.max_interval = max_interval
        self.disruption_duration = disruption_duration
        self.enabled = enabled

    def log(self, message: str, level: str = "INFO"):
        """Log with timestamp."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{timestamp}] [{level}] {message}", flush=True)

    def get_running_targets(self) -> List[docker.models.containers.Container]:
        """Get list of running target containers."""
        running = []
        for container_name in self.target_containers:
            try:
                container = self.client.containers.get(container_name)
                if container.status == "running":
                    running.append(container)
            except docker.errors.NotFound:
                self.log(f"Container {container_name} not found", "WARNING")
            except Exception as e:
                self.log(f"Error checking {container_name}: {e}", "ERROR")

        return running

    def chaos_event(self):
        """Execute a chaos event: stop a random node, wait, restart it."""
        running_containers = self.get_running_targets()

        if len(running_containers) < 2:
            self.log("Not enough running containers for safe chaos (need at least 2)", "WARNING")
            return

        # Pick a random target
        target = random.choice(running_containers)
        container_name = target.name

        try:
            # CHAOS: Stop the container
            self.log(f"🐒 CHAOS EVENT: Stopping {container_name}", "CHAOS")
            target.stop(timeout=5)
            self.log(f"✅ Stopped {container_name}", "CHAOS")

            # Wait during disruption
            self.log(
                f"⏳ Waiting {self.disruption_duration}s (cluster should maintain quorum with remaining nodes)",
                "INFO",
            )
            time.sleep(self.disruption_duration)

            # RECOVERY: Restart the container
            self.log(f"🔄 Restarting {container_name}", "CHAOS")
            target.start()
            self.log(f"✅ Restarted {container_name} (node will rejoin cluster)", "CHAOS")

        except Exception as e:
            self.log(f"Error during chaos event on {container_name}: {e}", "ERROR")

    def run(self):
        """Run chaos monkey loop."""
        if not self.enabled:
            self.log("Chaos Monkey is DISABLED (set CHAOS_ENABLED=true to enable)", "INFO")
            while True:
                time.sleep(60)
            return

        self.log("🐒 Chaos Monkey starting...", "INFO")
        self.log(f"Targets: {', '.join(self.target_containers)}", "INFO")
        self.log(f"Interval: {self.min_interval}-{self.max_interval}s", "INFO")
        self.log(f"Disruption duration: {self.disruption_duration}s", "INFO")
        self.log("", "INFO")

        # Initial delay to let cluster stabilize
        initial_delay = 30
        self.log(f"Waiting {initial_delay}s for cluster to stabilize...", "INFO")
        time.sleep(initial_delay)

        while True:
            try:
                # Execute chaos event
                self.chaos_event()

                # Wait random interval before next chaos
                next_interval = random.randint(self.min_interval, self.max_interval)
                self.log(f"😴 Next chaos event in {next_interval}s", "INFO")
                self.log("", "INFO")
                time.sleep(next_interval)

            except KeyboardInterrupt:
                self.log("Chaos Monkey stopping...", "INFO")
                break
            except Exception as e:
                self.log(f"Unexpected error: {e}", "ERROR")
                time.sleep(10)


def main():
    """Main entry point."""
    # Configuration from environment
    targets = os.getenv("CHAOS_TARGETS", "vectordb-node-1,vectordb-node-2,vectordb-node-3").split(
        ","
    )
    targets = [t.strip() for t in targets if t.strip()]

    min_interval = int(os.getenv("CHAOS_MIN_INTERVAL", "30"))
    max_interval = int(os.getenv("CHAOS_MAX_INTERVAL", "120"))
    disruption_duration = int(os.getenv("CHAOS_DISRUPTION_DURATION", "15"))
    enabled = os.getenv("CHAOS_ENABLED", "true").lower() in ["true", "1", "yes"]

    # Create and run chaos monkey
    monkey = ChaosMonkey(
        target_containers=targets,
        min_interval=min_interval,
        max_interval=max_interval,
        disruption_duration=disruption_duration,
        enabled=enabled,
    )

    monkey.run()


if __name__ == "__main__":
    main()
