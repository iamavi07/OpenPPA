`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Module Name: data_memory
// Description: 32 x 32-bit data memory for the single-cycle core.
//              - Synchronous write gated by mem_write.
//              - Asynchronous read.
//              - Addressed by the ALU-computed effective address (rs1 + offset).
//                The low bits of that address index the word array, keeping the
//                demo simple (data_mem[i] = i on reset).
//////////////////////////////////////////////////////////////////////////////////

module data_memory(
    input             clk,
    input             rst,
    input      [31:0] addr,       // effective address from ALU
    input      [31:0] wr_data,    // store data (rs2)
    input             mem_write,
    output     [31:0] data_out
);

    reg [31:0] data_mem [31:0];
    integer i;

    always @(posedge clk) begin
        if (rst) begin
            for (i = 0; i < 32; i = i + 1)
                data_mem[i] <= i;
        end
        else if (mem_write) begin
            data_mem[addr[4:0]] <= wr_data;
        end
    end

    assign data_out = data_mem[addr[4:0]];

endmodule
