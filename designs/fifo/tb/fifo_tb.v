// Self-checking testbench for fifo_system_top (baseline and modified versions).
//
// A reference queue model runs next to the DUT. Every cycle it checks
// empty, full, count and (when not empty) dout against the model, under random
// writes and reads, including writes when full and reads when empty.
// Uses only top-level ports, so it also runs on the gate-level netlists the
// flow writes (results/.../1_2_yosys.v and 6_final.v).
//
//   RTL:   iverilog -g2012 -DRTL -P fifo_tb.DEPTH=16 fifo_tb.v <rtl files>
//   Gate:  iverilog -g2012 -P fifo_tb.DEPTH=16 fifo_tb.v 6_final.v cells.v
// Prints "PASS <n> cycles" or "FAIL ..." and finishes.
`timescale 1ns/1ps
module fifo_tb;
    parameter integer WIDTH  = 8;
    parameter integer DEPTH  = 16;
    parameter integer CYCLES = 4000;
    localparam integer CW = $clog2(DEPTH) + 1;

    reg              clk = 1'b0, rst_n = 1'b0, wr_en = 1'b0, rd_en = 1'b0;
    reg  [WIDTH-1:0] din = 0;
    wire [WIDTH-1:0] dout;
    wire             full, empty;
    wire [CW-1:0]    count;

`ifdef RTL
    fifo_system_top #(.WIDTH(WIDTH), .DEPTH(DEPTH)) dut (
`else
    fifo_system_top dut (
`endif
        .clk(clk), .rst_n(rst_n), .wr_en(wr_en), .din(din), .rd_en(rd_en),
        .dout(dout), .full(full), .empty(empty), .count(count));

    reg [WIDTH-1:0] model [0:DEPTH-1];
    integer head = 0, level = 0, errors = 0, cyc, seed = 7, writes = 0, reads = 0;

    always #5 clk = ~clk;

    task check;
        begin
            if (empty !== (level == 0) || full !== (level == DEPTH) || count !== level[CW-1:0] ||
                (level != 0 && dout !== model[head])) begin
                errors = errors + 1;
                if (errors <= 5)
                    $display("FAIL cycle %0d: level=%0d empty=%b full=%b count=%0d dout=%h expected=%h",
                             cyc, level, empty, full, count, dout, level ? model[head] : {WIDTH{1'bx}});
            end
        end
    endtask

    initial begin
        repeat (2) @(negedge clk);
        rst_n = 1'b1;
        for (cyc = 0; cyc < CYCLES; cyc = cyc + 1) begin
            @(negedge clk);
            check;
            // Phases bias towards filling, draining and mixed traffic.
            case ((cyc / 400) % 3)
                0: begin wr_en = ($random(seed) % 4) != 0; rd_en = ($random(seed) % 4) == 0; end
                1: begin wr_en = ($random(seed) % 4) == 0; rd_en = ($random(seed) % 4) != 0; end
                default: begin wr_en = $random(seed); rd_en = $random(seed); end
            endcase
            din = $random(seed);
            @(posedge clk);
            #1;
            // Update the model with what the DUT should have done at this edge.
            begin : model_update
                reg w, r;
                w = wr_en && (level != DEPTH);
                r = rd_en && (level != 0);
                if (w) begin model[(head + level) % DEPTH] = din; writes = writes + 1; end
                if (r) begin head = (head + 1) % DEPTH; reads = reads + 1; end
                level = level + w - r;
            end
        end
        if (errors == 0)
            $display("PASS %0d cycles (%0d writes, %0d reads)", CYCLES, writes, reads);
        else
            $display("FAIL %0d mismatches in %0d cycles", errors, CYCLES);
        $finish;
    end
endmodule
