`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Module Name: register_file
// Description: 32 x 32-bit register file.
//              - Two asynchronous read ports.
//              - One synchronous write port (write-back), gated by reg_write.
//              - x0 is hardwired to 0 (writes to x0 are ignored).
//              - On reset each register is seeded with its index (reg_mem[i] = i)
//                so the demo program has known, non-zero source operands.
//////////////////////////////////////////////////////////////////////////////////

module register_file(
    input             clk,
    input             rst,
    input      [4:0]  read_reg_num1,   // rs1 read address
    input      [4:0]  read_reg_num2,   // rs2 read address
    input      [4:0]  write_reg_num,   // rd write address
    input      [31:0] write_data,      // write-back data
    input             reg_write,        // write enable
    output     [31:0] read_data1,
    output     [31:0] read_data2
);

    reg [31:0] reg_mem [31:0];
    integer i;

    always @(posedge clk) begin
        if (rst) begin
            for (i = 0; i < 32; i = i + 1)
                reg_mem[i] <= i;
        end
        else if (reg_write && (write_reg_num != 5'd0)) begin
            reg_mem[write_reg_num] <= write_data;
        end
    end

    // Asynchronous reads; x0 always reads as 0.
    assign read_data1 = (read_reg_num1 == 5'd0) ? 32'd0 : reg_mem[read_reg_num1];
    assign read_data2 = (read_reg_num2 == 5'd0) ? 32'd0 : reg_mem[read_reg_num2];

endmodule
