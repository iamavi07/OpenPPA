`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Module Name: data_path
// Description: Datapath for the single-cycle RV32I core. Contains the register
//              file (rfu), the ALU, the data memory (dmu), the ALU operand-B mux,
//              the write-back mux, and the branch comparator.
//////////////////////////////////////////////////////////////////////////////////

module data_path(
    input             clk,
    input             rst,
    input      [4:0]  rs1,
    input      [4:0]  rs2,
    input      [4:0]  rd,
    input      [3:0]  alu_control,
    input             alu_src,        // 0 = register, 1 = immediate
    input             reg_write,
    input             mem_write,
    input      [1:0]  wb_sel,         // 00 ALU, 01 memory, 10 immediate, 11 PC+4
    input             branch,
    input      [2:0]  funct3,         // branch condition select
    input      [31:0] imm,
    input      [31:0] pc_plus4,
    output            branch_taken
);

    wire [31:0] read_data1;
    wire [31:0] read_data2;
    wire [31:0] write_data_alu;   // ALU result (name preserved for testbench)
    wire [31:0] data_out;         // data memory read (name preserved for testbench)
    wire [31:0] alu_operand_b;
    reg  [31:0] wb_data;

    /////////////////////////////////////////////////////////////////////////////
    // Register file
    /////////////////////////////////////////////////////////////////////////////
    register_file rfu(
        .clk           (clk),
        .rst           (rst),
        .read_reg_num1 (rs1),
        .read_reg_num2 (rs2),
        .write_reg_num (rd),
        .write_data    (wb_data),
        .reg_write     (reg_write),
        .read_data1    (read_data1),
        .read_data2    (read_data2)
    );

    /////////////////////////////////////////////////////////////////////////////
    // ALU operand-B mux and ALU
    /////////////////////////////////////////////////////////////////////////////
    assign alu_operand_b = alu_src ? imm : read_data2;

    alu alu_unit(
        .src1        (read_data1),
        .src2        (alu_operand_b),
        .alu_control (alu_control),
        .result      (write_data_alu)
    );

    /////////////////////////////////////////////////////////////////////////////
    // Data memory (effective address = ALU result, store data = rs2)
    /////////////////////////////////////////////////////////////////////////////
    data_memory dmu(
        .clk       (clk),
        .rst       (rst),
        .addr      (write_data_alu),
        .wr_data   (read_data2),
        .mem_write (mem_write),
        .data_out  (data_out)
    );

    /////////////////////////////////////////////////////////////////////////////
    // Write-back source mux
    /////////////////////////////////////////////////////////////////////////////
    always @(*) begin
        case (wb_sel)
            2'b00  : wb_data = write_data_alu; // ALU result
            2'b01  : wb_data = data_out;       // load
            2'b10  : wb_data = imm;            // LUI
            2'b11  : wb_data = pc_plus4;       // JAL link
            default: wb_data = write_data_alu;
        endcase
    end

    /////////////////////////////////////////////////////////////////////////////
    // Branch comparator
    /////////////////////////////////////////////////////////////////////////////
    reg cmp;
    always @(*) begin
        case (funct3)
            3'b000 : cmp = (read_data1 == read_data2);                     // beq
            3'b001 : cmp = (read_data1 != read_data2);                     // bne
            3'b100 : cmp = ($signed(read_data1) <  $signed(read_data2));   // blt
            3'b101 : cmp = ($signed(read_data1) >= $signed(read_data2));   // bge
            3'b110 : cmp = (read_data1 <  read_data2);                     // bltu
            3'b111 : cmp = (read_data1 >= read_data2);                     // bgeu
            default: cmp = 1'b0;
        endcase
    end

    assign branch_taken = branch & cmp;

endmodule
