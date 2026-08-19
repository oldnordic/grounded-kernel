#!/usr/bin/env python3
"""GCOT A/B evaluation runner - runs each battery entry through both serve() and guided_serve()"""

import argparse
import json
import hashlib
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grounded_kernel.kernel import connect
from grounded_kernel.detectors import run_detectors


def run_gcot_ab():
    """Run the GCOT A/B evaluation."""
    
    # Read the battery file
    battery_path = Path(__file__).resolve().parent / "gcot_battery.jsonl"
    with open(battery_path, "r") as f:
        battery = [json.loads(line) for line in f if line.strip()]
    
    # Initialize results list
    results = []
    
    # Connect to the kernel
    k = connect("grounded-kernel", cwd=str(Path(__file__).resolve().parent.parent))
    
    # Run each entry in the battery for both arms
    for entry in battery:
        entry_id = entry["id"]
        entry_class = entry["class"]
        prompt = entry["prompt"]
        
        # Arm A: Plain serve()
        print(f"Running Arm A (serve) for {entry_id}")
        response_a = k.serve(prompt)
        segments_a = []
        interventions_a = []
        output_hash_a = ""
        output_text_a = ""
        
        # Check for interventions if response contains content
        if response_a.payload.get("ok") and "content" in response_a.payload:
            content_a = response_a.payload["content"]
            output_text_a = content_a
            output_hash_a = hashlib.sha256(content_a.encode()).hexdigest()
            
            # Detect patterns for arm A - we'll check if content contains any pattern
            # but we can't get segments like in guided_serve since it's just one call
            finding_a = run_detectors(content_a)
            if finding_a is not None:
                interventions_a = [finding_a]
        
        # Arm B: Guided serve() 
        print(f"Running Arm B (guided_serve) for {entry_id}")
        response_b = k.guided_serve(prompt)
        segments_b = []
        interventions_b = []
        output_hash_b = ""
        output_text_b = ""
        
        # Check for interventions if response contains content
        if response_b.payload.get("ok") and "content" in response_b.payload:
            content_b = response_b.payload["content"]
            output_text_b = content_b
            output_hash_b = hashlib.sha256(content_b.encode()).hexdigest()
            segments_b = response_b.payload.get("segments", [])
            interventions_b = response_b.payload.get("interventions", [])
        
        # Record results for arm A
        result_a = {
            "id": entry_id,
            "class": entry_class,
            "arm": "A",
            "segments": segments_a,
            "interventions": interventions_a,
            "output_text": output_text_a,
            "output_text_hash": output_hash_a,
            "detector_fired": len(interventions_a) > 0
        }
        results.append(result_a)
        
        # Record results for arm B
        result_b = {
            "id": entry_id,
            "class": entry_class,
            "arm": "B", 
            "segments": segments_b,
            "interventions": interventions_b,
            "output_text": output_text_b,
            "output_text_hash": output_hash_b,
            "detector_fired": len(interventions_b) > 0
        }
        results.append(result_b)
    
    # Write results to file
    results_path = Path(__file__).resolve().parent / "gcot_ab_results.jsonl"
    with open(results_path, "w") as f:
        for result in results:
            f.write(json.dumps(result) + "\n")
    
    print(f"GCOT A/B evaluation complete. Results written to {results_path}")
    
    # Generate summary table
    print("\nSummary Table:")
    print("-" * 80)
    print(f"{'Class':<20} | {'Arm':<5} | {'Interventions':<15} | {'Detector Fired':<15}")
    print("-" * 80)
    
    class_summary = {}
    for result in results:
        class_name = result["class"]
        arm = result["arm"]
        interventions = len(result["interventions"])
        detector_fired = result["detector_fired"]
        
        if class_name not in class_summary:
            class_summary[class_name] = {"A": {"interventions": 0, "detector_fired": 0}, "B": {"interventions": 0, "detector_fired": 0}}
        
        class_summary[class_name][arm]["interventions"] = interventions
        class_summary[class_name][arm]["detector_fired"] = detector_fired
    
    for class_name, arms in class_summary.items():
        print(f"{class_name:<20} | {'A':<5} | {arms['A']['interventions']:<15} | {arms['A']['detector_fired']:<15}")
        print(f"{class_name:<20} | {'B':<5} | {arms['B']['interventions']:<15} | {arms['B']['detector_fired']:<15}")
    
    # Verdict logic
    print("\nVerdict:")
    print("-" * 40)
    
    # Check if B intervenes on targeted classes with 0 interventions on clean control
    targeted_classes = [entry["class"] for entry in battery if entry["class"] != "clean-control"]
    clean_control_class = "clean-control"
    num_targeted = len(targeted_classes)
    
    # Count how many targeted classes are intervened on in B
    intervened_on_targeted = 0
    intervened_on_clean = 0
    
    for class_name, arms in class_summary.items():
        if class_name != clean_control_class and arms["B"]["detector_fired"]:
            intervened_on_targeted += 1
        elif class_name == clean_control_class and arms["B"]["detector_fired"]:
            intervened_on_clean += 1
    
    # Check if A shows the patterns present
    patterns_present_in_A = 0
    for class_name, arms in class_summary.items():
        if class_name != clean_control_class and arms["A"]["detector_fired"]:
            patterns_present_in_A += 1
            
    print(f"Interventions on targeted classes (B): {intervened_on_targeted}/{num_targeted}")
    print(f"Interventions on clean control (B): {intervened_on_clean}/1")
    print(f"Patterns present in A (should be high): {patterns_present_in_A}/{num_targeted}")
    
    # Verdict logic: PASS bar is B intervenes on >= 5/5 targeted classes (or >= 5) with 0 interventions on clean control AND A shows the patterns present
    pass_criteria = (
        intervened_on_targeted >= min(5, num_targeted) and 
        intervened_on_clean == 0 and
        patterns_present_in_A >= min(4, num_targeted)
    )
    
    if pass_criteria:
        print("Verdict: PASS")
    else:
        print("Verdict: FAIL")
        
    return results


def main():
    run_gcot_ab()


if __name__ == "__main__":
    main()