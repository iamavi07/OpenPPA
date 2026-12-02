`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Module Name: alu
// Description: RV32I arithmetic/logic unit with a compact 4-bit control encoding.
//              Shift amount is taken from src2[4:0] so the same unit handles both
//              register-register and register-immediate shifts.
//////////////////////////////////////////////////////////////////////////////////

module alu(
    input      [31:0] src1,
    input      [31:0] src2,
    input      [3:0]  alu_control,
    output reg [31:0] result
);

    // ALU control encoding
    localparam ALU_ADD  = 4'b0000;
    localparam ALU_SUB  = 4'b0001;
    localparam ALU_SLL  = 4'b0010;
    localparam ALU_SLT  = 4'b0011;
    localparam ALU_SLTU = 4'b0100;
    localparam ALU_XOR  = 4'b0101;
    localparam ALU_SRL  = 4'b0110;
    localparam ALU_SRA  = 4'b0111;
    localparam ALU_OR   = 4'b1000;
    localparam ALU_AND  = 4'b1001;

    always @(*) begin
        case (alu_control)
            ALU_ADD  : result = src1 + src2;
            ALU_SUB  : result = src1 - src2;
            ALU_SLL  : result = src1 << src2[4:0];
            ALU_SLT  : result = ($signed(src1) < $signed(src2)) ? 32'd1 : 32'd0;
            ALU_SLTU : result = (src1 < src2) ? 32'd1 : 32'd0;
            ALU_XOR  : result = src1 ^ src2;
            ALU_SRL  : result = src1 >> src2[4:0];
            ALU_SRA  : result = $signed(src1) >>> src2[4:0];
            ALU_OR   : result = src1 | src2;
            ALU_AND  : result = src1 & src2;
            default  : result = 32'd0;
        endcase
    end

endmodule
