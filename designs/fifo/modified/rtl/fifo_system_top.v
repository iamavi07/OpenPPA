// Top level used for implementation: one sync_fifo with its ports brought out.
module fifo_system_top #(
    parameter integer WIDTH = 8,
    parameter integer DEPTH = 16
) (
    input  wire                     clk,
    input  wire                     rst_n,
    input  wire                     wr_en,
    input  wire [WIDTH-1:0]         din,
    input  wire                     rd_en,
    output wire [WIDTH-1:0]         dout,
    output wire                     full,
    output wire                     empty,
    output wire [$clog2(DEPTH):0]   count
);
    sync_fifo #(.WIDTH(WIDTH), .DEPTH(DEPTH)) u_fifo (
        .clk(clk), .rst_n(rst_n),
        .wr_en(wr_en), .din(din),
        .rd_en(rd_en), .dout(dout),
        .full(full), .empty(empty), .count(count)
    );
endmodule
