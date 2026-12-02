`timescale 1ns / 1ps
////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// Module Name: top_riscv
// Project Name: RISC-V (single-cycle RV32I)
// Description: Top level that wires the instruction fetch unit, instruction memory,
//              control unit, immediate generator and datapath into a single-cycle
//              RISC-V core.
////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

module top_riscv(
    input         clk,
    input         reset,
    // Added for OpenPPA: without outputs, synthesis removes the whole core
    // as unobservable logic. Everything that affects the PC (register file,
    // ALU, data memory, branch logic) is kept.
    output [31:0] pc_out,
    output [31:0] instr_out
);

    // Fetch / instruction
    wire [31:0] pc;                 // program counter (referenced by testbench)
    wire [31:0] pc_plus4;
    wire [31:0] instruction_out;    // current instruction (referenced by testbench)

    // Instruction field decode
    wire [6:0]  opcode = instruction_out[6:0];
    wire [2:0]  funct3 = instruction_out[14:12];
    wire [6:0]  funct7 = instruction_out[31:25];
    wire [4:0]  rs1    = instruction_out[19:15];
    wire [4:0]  rs2    = instruction_out[24:20];
    wire [4:0]  rd     = instruction_out[11:7];

    // Control signals
    wire        reg_write;
    wire        alu_src;
    wire        mem_read;
    wire        mem_write;
    wire [1:0]  wb_sel;
    wire        branch;
    wire        jump;
    wire [3:0]  alu_control;

    // Immediate and branch resolution
    wire [31:0] imm;
    wire        branch_taken;

    /////////////////////////////////////////////////////////////////////////////
    // Instruction fetch unit (program counter + next-PC logic)
    /////////////////////////////////////////////////////////////////////////////
    instruction_fetch_unit ifu(
        .clk          (clk),
        .reset        (reset),
        .imm          (imm),
        .branch_taken (branch_taken),
        .jump         (jump),
        .pc           (pc),
        .pc_plus4     (pc_plus4)
    );

    /////////////////////////////////////////////////////////////////////////////
    // Instruction memory (ROM)
    /////////////////////////////////////////////////////////////////////////////
    instruction_memory imu(
        .clk              (clk),
        .pc               (pc),
        .reset            (reset),
        .instruction_code (instruction_out)
    );

    /////////////////////////////////////////////////////////////////////////////
    // Immediate generator
    /////////////////////////////////////////////////////////////////////////////
    imm_gen ig(
        .instr (instruction_out),
        .imm   (imm)
    );

    /////////////////////////////////////////////////////////////////////////////
    // Control unit
    /////////////////////////////////////////////////////////////////////////////
    control_unit cu(
        .reset       (reset),
        .opcode      (opcode),
        .funct3      (funct3),
        .funct7      (funct7),
        .reg_write   (reg_write),
        .alu_src     (alu_src),
        .mem_read    (mem_read),
        .mem_write   (mem_write),
        .wb_sel      (wb_sel),
        .branch      (branch),
        .jump        (jump),
        .alu_control (alu_control)
    );

    /////////////////////////////////////////////////////////////////////////////
    // Datapath
    /////////////////////////////////////////////////////////////////////////////
    data_path dpu(
        .clk          (clk),
        .rst          (reset),
        .rs1          (rs1),
        .rs2          (rs2),
        .rd           (rd),
        .alu_control  (alu_control),
        .alu_src      (alu_src),
        .reg_write    (reg_write),
        .mem_write    (mem_write),
        .wb_sel       (wb_sel),
        .branch       (branch),
        .funct3       (funct3),
        .imm          (imm),
        .pc_plus4     (pc_plus4),
        .branch_taken (branch_taken)
    );

    assign pc_out    = pc;
    assign instr_out = instruction_out;
endmodule
