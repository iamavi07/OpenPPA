// Parameterized synchronous FIFO - modified version (Design B).
//
// Same ports and cycle-by-cycle behaviour as the baseline (the same testbench
// passes on both). What changed:
//   1. No fill-level register. The pointers carry one extra wrap bit, and
//      full/empty come from comparing them.
//   2. full and empty are registered: they are computed from the next pointer
//      values, so the comparators sit before a flip-flop instead of in front
//      of the output ports.
//   3. count is derived as wr_ptr - rd_ptr.
module sync_fifo #(
    parameter integer WIDTH = 8,
    parameter integer DEPTH = 16
) (
    input  wire                     clk,
    input  wire                     rst_n,
    input  wire                     wr_en,
    input  wire [WIDTH-1:0]         din,
    input  wire                     rd_en,
    output wire [WIDTH-1:0]         dout,
    output reg                      full,
    output reg                      empty,
    output wire [$clog2(DEPTH):0]   count
);
    localparam integer AW = $clog2(DEPTH);

    reg  [WIDTH-1:0] mem [0:DEPTH-1];
    reg  [AW:0]      wr_ptr, rd_ptr;   // MSB is the wrap bit

    wire do_write = wr_en && !full;
    wire do_read  = rd_en && !empty;

    wire [AW:0] wr_next = wr_ptr + {{AW{1'b0}}, do_write};
    wire [AW:0] rd_next = rd_ptr + {{AW{1'b0}}, do_read};

    assign dout  = mem[rd_ptr[AW-1:0]];
    assign count = wr_ptr - rd_ptr;

    always @(posedge clk) begin
        if (do_write)
            mem[wr_ptr[AW-1:0]] <= din;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= {(AW+1){1'b0}};
            rd_ptr <= {(AW+1){1'b0}};
            empty  <= 1'b1;
            full   <= 1'b0;
        end else begin
            wr_ptr <= wr_next;
            rd_ptr <= rd_next;
            empty  <= (wr_next == rd_next);
            full   <= (wr_next[AW] != rd_next[AW]) && (wr_next[AW-1:0] == rd_next[AW-1:0]);
        end
    end
endmodule
