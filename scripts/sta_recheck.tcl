# Independent re-timing of a finished run with OpenROAD/OpenSTA, outside ORFS's
# report scripts and OpenPPA's extraction. Reads the final database, SDC and
# extracted SPEF, and prints the numbers OpenPPA reports.
# Usage: scripts/sta_recheck.sh <run_id|run_dir>
set run_dir $::env(RUN_DIR)
set base [lindex [glob -directory $run_dir/results -type d */*/base] 0]
set platform [lindex [file split [string range $base [string length $run_dir/results/] end]] 0]
set lib_dir /OpenROAD-flow-scripts/flow/platforms/$platform/lib
foreach lib [glob -nocomplain $lib_dir/*typical*.lib $lib_dir/*tt_025C*.lib] { read_liberty $lib }
read_db $base/6_final.odb
read_sdc $base/6_final.sdc
if { [file exists $base/6_final.spef] } {
  read_spef $base/6_final.spef
  puts "RECHECK parasitics 6_final.spef"
}
puts "RECHECK wns_ns [format %.4f [sta::time_sta_ui [sta::worst_slack_cmd max]]]"
puts "RECHECK tns_ns [format %.4f [sta::time_sta_ui [sta::total_negative_slack_cmd max]]]"
puts "RECHECK setup_violations [sta::endpoint_violation_count max]"
puts "RECHECK hold_violations [sta::endpoint_violation_count min]"
puts "RECHECK sequential_cells [llength [all_registers -cells]]"
report_design_area
report_power
report_checks -path_delay max -format full_clock_expanded -digits 4
