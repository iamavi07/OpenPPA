`timescale 1ns / 1ps
/////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// Module Name: control_unit
// Description: Main + ALU decoder for a single-cycle RV32I core. Produces datapath
//              control signals from opcode/funct3/funct7.
//
//   reg_write  : write result back into the register file
//   alu_src    : ALU operand B select (0 = register, 1 = immediate)
//   mem_read   : data memory read enable (informational)
//   mem_write  : data memory write enable (stores)
//   wb_sel     : write-back source (00 = ALU, 01 = memory, 10 = immediate/LUI, 11 = PC+4/JAL)
//   branch     : instruction is a conditional branch
//   jump       : instruction is JAL
//   alu_control: 4-bit ALU operation select
/////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

module control_unit(
    input            reset,
    input      [6:0] opcode,
    input      [2:0] funct3,
    input      [6:0] funct7,
    output reg       reg_write,
    output reg       alu_src,
    output reg       mem_read,
    output reg       mem_write,
    output reg [1:0] wb_sel,
    output reg       branch,
    output reg       jump,
    output reg [3:0] alu_control
);

    // ALU control encoding (matches alu.v)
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

    // Opcodes
    localparam OP_RTYPE  = 7'b0110011;
    localparam OP_ITYPE  = 7'b0010011;
    localparam OP_LOAD   = 7'b0000011;
    localparam OP_STORE  = 7'b0100011;
    localparam OP_BRANCH = 7'b1100011;
    localparam OP_LUI    = 7'b0110111;
    localparam OP_JAL    = 7'b1101111;

    // Shared ALU-op decode for R-type and I-type arithmetic.
    // For I-type only funct3 == 3'b101 uses funct7[5] (SRAI vs SRLI); the
    // caller decides whether funct7 is meaningful (I-type ADDI ignores it).
    function [3:0] decode_alu;
        input [2:0] f3;
        input       f7_5;   // funct7 bit 5 (distinguishes ADD/SUB, SRL/SRA)
        begin
            case (f3)
                3'b000 : decode_alu = f7_5 ? ALU_SUB : ALU_ADD;
                3'b001 : decode_alu = ALU_SLL;
                3'b010 : decode_alu = ALU_SLT;
                3'b011 : decode_alu = ALU_SLTU;
                3'b100 : decode_alu = ALU_XOR;
                3'b101 : decode_alu = f7_5 ? ALU_SRA : ALU_SRL;
                3'b110 : decode_alu = ALU_OR;
                3'b111 : decode_alu = ALU_AND;
                default: decode_alu = ALU_ADD;
            endcase
        end
    endfunction

    always @(*) begin
        // Safe defaults (avoids latches, defaults to a NOP-ish add)
        reg_write   = 1'b0;
        alu_src     = 1'b0;
        mem_read    = 1'b0;
        mem_write   = 1'b0;
        wb_sel      = 2'b00;
        branch      = 1'b0;
        jump        = 1'b0;
        alu_control = ALU_ADD;

        if (!reset) begin
            case (opcode)

                OP_RTYPE: begin
                    reg_write   = 1'b1;
                    alu_src     = 1'b0;
                    wb_sel      = 2'b00;
                    alu_control = decode_alu(funct3, funct7[5]);
                end

                OP_ITYPE: begin
                    reg_write = 1'b1;
                    alu_src   = 1'b1;
                    wb_sel    = 2'b00;
                    // Only shift-right immediate looks at funct7[5]; other
                    // I-type ops ignore funct7 entirely.
                    if (funct3 == 3'b101)
                        alu_control = decode_alu(funct3, funct7[5]);
                    else
                        alu_control = decode_alu(funct3, 1'b0);
                end

                OP_LOAD: begin
                    reg_write   = 1'b1;
                    alu_src     = 1'b1;   // address = rs1 + imm
                    mem_read    = 1'b1;
                    wb_sel      = 2'b01;  // write memory data back
                    alu_control = ALU_ADD;
                end

                OP_STORE: begin
                    alu_src     = 1'b1;   // address = rs1 + imm
                    mem_write   = 1'b1;
                    alu_control = ALU_ADD;
                end

                OP_BRANCH: begin
                    branch      = 1'b1;
                    alu_src     = 1'b0;
                    alu_control = ALU_SUB; // comparator lives in datapath
                end

                OP_LUI: begin
                    reg_write = 1'b1;
                    wb_sel    = 2'b10;    // immediate straight to register
                end

                OP_JAL: begin
                    reg_write = 1'b1;
                    jump      = 1'b1;
                    wb_sel    = 2'b11;    // link register = PC + 4
                end

                default: begin
                    // treated as NOP via defaults
                end
            endcase
        end
    end

endmodule
