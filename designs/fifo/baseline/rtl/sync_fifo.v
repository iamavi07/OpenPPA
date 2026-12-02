// Parameterized synchronous FIFO - baseline version (Design A).
//
// * WIDTH-bit data, DEPTH entries (DEPTH must be a power of two).
// * Show-ahead read: dout always holds the oldest entry while !empty;
//   rd_en pops it.
// * A write is accepted when wr_en && !full, a read when rd_en && !empty.
// * Status: a fill-level register `count` drives full, empty and the count output.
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
    output wire                     full,
    output wire                     empty,
    output wire [$clog2(DEPTH):0]   count
);
    localparam integer AW = $clog2(DEPTH);

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    reg [AW-1:0]    wr_ptr, rd_ptr;
    reg [AW:0]      level;

    wire do_write = wr_en && !full;
    wire do_read  = rd_en && !empty;

    assign full  = (level == DEPTH);
    assign empty = (level == 0);
    assign count = level;
    assign dout  = mem[rd_ptr];

    always @(posedge clk) begin
        if (do_write)
            mem[wr_ptr] <= din;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= {AW{1'b0}};
            rd_ptr <= {AW{1'b0}};
            level  <= {(AW+1){1'b0}};
        end else begin
            if (do_write)
                wr_ptr <= wr_ptr + 1'b1;
            if (do_read)
                rd_ptr <= rd_ptr + 1'b1;
            case ({do_write, do_read})
                2'b10:   level <= level + 1'b1;
                2'b01:   level <= level - 1'b1;
                default: level <= level;
            endcase
        end
    end
endmodule
