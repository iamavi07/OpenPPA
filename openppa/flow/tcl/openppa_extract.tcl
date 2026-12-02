# OpenPPA timing extraction, run through ORFS `make run RUN_SCRIPT=...` so the
# platform and design variables are set.
#
# Loads the most advanced design database the run produced (6_final.odb, or an
# earlier stage for synthesis-only and failed runs), loads parasitics the way
# ORFS times that stage, and writes to $OPENPPA_OUT:
#   summary.json      stage, parasitics, WNS/TNS (seconds), violation counts, register count
#   timing_paths.json the 5 worst setup paths and 3 worst hold paths, pin by pin
# Each query is wrapped in catch so that one failure does not lose the rest.

source $::env(SCRIPTS_DIR)/load.tcl

set out_dir $::env(OPENPPA_OUT)
file mkdir $out_dir

proc jstr { s } { return "\"[string map {\\ \\\\ \" \\\" \n \\n \t \\t} $s]\"" }
proc jnum { x } {
  if { $x eq "" || [string is double -strict $x] == 0 } { return null }
  return $x
}
proc write_file { path text } {
  set fh [open $path w]
  puts $fh $text
  close $fh
}

set stage_file ""
foreach f {6_final.odb 5_route.odb 5_1_grt.odb 4_cts.odb 3_place.odb 2_floorplan.odb 1_synth.odb} {
  if { [file exists $::env(RESULTS_DIR)/$f] } { set stage_file $f ; break }
}
if { $stage_file eq "" } {
  puts "OpenPPA: no design database in $::env(RESULTS_DIR)"
  exit 1
}
puts "OpenPPA: extracting timing from $stage_file"
load_design $stage_file
set stage [file rootname $stage_file]
set parasitics none
if { [catch { set parasitics [orfs_load_parasitics $stage] } err] } {
  puts "OpenPPA: parasitics not loaded: $err"
}

proc path_json { pe } {
  set pts {}
  set arrival ""
  catch {
    foreach pt [get_property $pe points] {
      set pin [get_property $pt pin]
      set arrival [get_property $pt arrival]
      set cell ""
      catch { set cell [get_property [get_lib_cells -of_objects [get_cells -of_objects $pin]] name] }
      lappend pts "{\"pin\": [jstr [get_full_name $pin]], \"cell\": [jstr $cell], \"arrival\": [jnum $arrival]}"
    }
  }
  return "{\"startpoint\": [jstr [get_full_name [get_property $pe startpoint]]],\
    \"endpoint\": [jstr [get_full_name [get_property $pe endpoint]]],\
    \"slack\": [jnum [get_property $pe slack]], \"arrival\": [jnum $arrival], \"points\": \[[join $pts ,]\]}"
}

if { [catch {
  set groups {}
  foreach {delay n} {max 5 min 3} {
    set items {}
    foreach pe [find_timing_paths -path_delay $delay -group_path_count $n -endpoint_path_count 1 -sort_by_slack] {
      if { [catch { lappend items [path_json $pe] } perr] } { puts "OpenPPA: path skipped: $perr" }
    }
    lappend groups "[jstr $delay]: \[[join $items ,\n]\]"
  }
  write_file $out_dir/timing_paths.json "{\"stage\": [jstr $stage], \"parasitics\": [jstr $parasitics],\
    \"time_unit_s\": [sta::time_ui_sta 1], [join $groups ,\n]}"
} err] } {
  puts "OpenPPA: timing path extraction failed: $err"
}

set items [list "\"stage\": [jstr $stage]" "\"parasitics\": [jstr $parasitics]"]
catch { lappend items "\"worst_setup_slack_s\": [jnum [sta::worst_slack_cmd max]]" }
catch { lappend items "\"worst_hold_slack_s\": [jnum [sta::worst_slack_cmd min]]" }
catch { lappend items "\"tns_s\": [jnum [sta::total_negative_slack_cmd max]]" }
catch { lappend items "\"setup_violations\": [sta::endpoint_violation_count max]" }
catch { lappend items "\"hold_violations\": [sta::endpoint_violation_count min]" }
catch { lappend items "\"register_count\": [llength [all_registers -cells]]" }
write_file $out_dir/summary.json "{[join $items ,]}"
puts "OpenPPA: extraction written to $out_dir"
