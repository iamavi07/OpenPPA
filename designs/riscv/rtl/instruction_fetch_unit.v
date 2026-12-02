`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Module Name: instruction_fetch_unit
// Description: Program counter / next-PC logic for the single-cycle core.
//              - JAL and taken branches add the (already shifted) immediate to PC.
//              - Everything else advances by 4.
//              - pc_plus4 is exported for the JAL link value.
//////////////////////////////////////////////////////////////////////////////////

module instruction_fetch_unit(
    input             clk,
    input             reset,
    input      [31:0] imm,           // branch (B) or jump (J) offset, already << 1
    input             branch_taken,
    input             jump,
    output reg [31:0] pc,
    output     [31:0] pc_plus4
);

    assign pc_plus4 = pc + 32'd4;

    always @(posedge clk) begin
        if (reset)
            pc <= 32'd0;
        else if (jump || branch_taken)
            pc <= pc + imm;
        else
            pc <= pc + 32'd4;
    end

endmodule
