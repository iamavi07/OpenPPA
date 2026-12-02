`timescale 1ns / 1ps

module top_tb;

reg clk;
reg reset;

// DUT
top_riscv dut(
    .clk(clk),
    .reset(reset)
);

//////////////////////////////////////////////////////////
// Clock Generation (10 ns Period)
//////////////////////////////////////////////////////////

initial begin
    clk = 0;
    forever #5 clk = ~clk;
end

//////////////////////////////////////////////////////////
// Reset Generation
//////////////////////////////////////////////////////////

initial begin
    reset = 1;

    #20;
    reset = 0;
end

//////////////////////////////////////////////////////////
// Simulation Control
//////////////////////////////////////////////////////////

initial begin

    $display("\n==============================================");
    $display("      RISC-V PROCESSOR SIMULATION START");
    $display("==============================================");

    #500;

    $display("\n==============================================");
    $display("      SIMULATION FINISHED");
    $display("==============================================");

    $finish;

end

//////////////////////////////////////////////////////////
// Monitor Important Signals
//////////////////////////////////////////////////////////

initial
begin
    $monitor(
    "Time=%0t | PC=%h | Instr=%h | ALU=%h | DM=%h",
    $time,
    dut.pc,
    dut.instruction_out,
    dut.dpu.write_data_alu,
    dut.dpu.data_out
    );
end

//////////////////////////////////////////////////////////
// Register File Dump
//////////////////////////////////////////////////////////

always @(posedge clk)
begin
    if(!reset)
    begin
        $display("\n---------------- Register File ----------------");
        $display("x0 = %h", dut.dpu.rfu.reg_mem[0]);
        $display("x1 = %h", dut.dpu.rfu.reg_mem[1]);
        $display("x2 = %h", dut.dpu.rfu.reg_mem[2]);
        $display("x3 = %h", dut.dpu.rfu.reg_mem[3]);
        $display("x4 = %h", dut.dpu.rfu.reg_mem[4]);
        $display("x5 = %h", dut.dpu.rfu.reg_mem[5]);
        $display("x6 = %h", dut.dpu.rfu.reg_mem[6]);
        $display("x7 = %h", dut.dpu.rfu.reg_mem[7]);
        $display("x8 = %h", dut.dpu.rfu.reg_mem[8]);
    end
end

//////////////////////////////////////////////////////////
// Waveform Dump
//////////////////////////////////////////////////////////

initial
begin
    $dumpfile("riscv.vcd");
    $dumpvars(0, top_tb);
end

endmodule
